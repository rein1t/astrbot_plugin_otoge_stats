# -*- coding: utf-8 -*-
"""AstrBot 插件主入口：舞萌 DX 与中二节奏查歌及玩家 B50 实力画像。"""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools, register
from astrbot.core.config.astrbot_config import AstrBotConfig

from .core.binds import RinBindStore
from .core.cache import ChumaiCache
from .core.extra_catalog import EXTRA_LABELS, NO_COVER_GAMES, SONG_INFO_EXTRA_GAMES
from .core.jackets import cleanup_jacket_cache, ensure_jackets, has_hd_jacket, resolve_jacket_path, sync_all_jackets
from .core.leaderboard import parse_chuni_rank_args, query_chuni_rate_rank, resolve_rank_limit
from .core.lxns_client import ChumaiHttpClient, LxnsApiError, fetch_best_profile
from .core.query import (
    build_profile_card_data,
    search_songs,
    summarize_chunithm_profile,
    summarize_maimai_profile,
)
from .core.merge import BoardQueryError, query_chunithm_board, query_maimai_board, query_ongeki_board
from .core.render import (
    render_chuni_b30_card,
    render_chuni_rank_card,
    render_help_card,
    render_maimai_b50_card,
    render_ongeki_b110_card,
    render_song_info_card,
    render_song_info_composite,
)
from .core.rinnet_client import RinNetClient, RinNetError, validate_rinnet_base_url
from .core.song_info import parse_what_song_query, resolve_song_info_cards

PLUGIN_NAME = "astrbot_plugin_otoge_stats"
PLUGIN_VERSION = "1.0.0"
_AUTHOR = "in1t"

_RHYTHM_GAME_GUARD_RE = re.compile(
    r"(舞萌|maimai|mai\b|中二|chuni|chunithm|b50|b30|n20|s10|rating|查分|推分|落雪|水鱼|鸟加|定数|底力)",
    re.IGNORECASE,
)


def should_allow_profile_query(message_str: str, friend_code: str = "") -> bool:
    """防误触守卫：未提供好友码时，消息中必须包含音游关键词才允许查 B50。"""
    if str(friend_code or "").strip():
        return True
    return bool(_RHYTHM_GAME_GUARD_RE.search(str(message_str or "")))


@register(
    PLUGIN_NAME,
    _AUTHOR,
    "音游统计信息",
    PLUGIN_VERSION,
)
class ChumaiStatsPlugin(Star):
    """舞萌中二音游情报与实力画像插件主类（薄壳）。"""

    def __init__(self, context: Context, config: AstrBotConfig) -> None:
        super().__init__(context)
        self.config = config
        data_dir = Path(StarTools.get_data_dir(PLUGIN_NAME))
        self.cache = ChumaiCache(data_dir)
        self.binds = RinBindStore(data_dir)
        self.rinnet_client = self._build_rinnet_client()
        loaded = self.cache.load_from_disk(
            enable_jp_diff=self._cfg_bool("enable_jp_diff", True),
            enable_chunirec_stats=self._cfg_bool("enable_chunirec_stats", True),
        )
        logger.info(
            "%s 已从本地缓存加载：舞萌 %d 首，中二 %d 首，音击 %d 首；%s",
            PLUGIN_NAME,
            loaded["maimai"],
            loaded["chunithm"],
            loaded["ongeki"],
            "、".join(f"{EXTRA_LABELS[g]} {loaded.get(g, 0)} 首" for g in SONG_INFO_EXTRA_GAMES),
        )

        self.client = ChumaiHttpClient(timeout=self._cfg_int("request_timeout", 15, 5, 60))
        self._recent_profiles: dict[tuple[str, str], tuple[float, dict]] = {}
        self._bg_task: asyncio.Task | None = None
        self._jacket_task: asyncio.Task | None = None
        self._ensure_bg_task()

    def _ensure_bg_task(self) -> None:
        if self._bg_task is not None and not self._bg_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
            self._bg_task = loop.create_task(self._background_refresh_loop())
        except RuntimeError:
            logger.debug("otoge_stats 初始化时未检测到运行中事件循环，将在 initialize 中启动后台任务")

    async def initialize(self) -> None:
        """AstrBot 异步生命周期钩子：兜底启动后台刷新任务。"""
        self._ensure_bg_task()

    def _cfg_str(self, key: str, default: str = "") -> str:
        val = self.config.get(key, default) if isinstance(self.config, dict) else default
        return str(val).strip() if val is not None else default

    def _cfg_bool(self, key: str, default: bool = True) -> bool:
        val = self.config.get(key, default) if isinstance(self.config, dict) else default
        return bool(val) if val is not None else default

    def _cfg_int(self, key: str, default: int, min_v: int, max_v: int) -> int:
        val = self.config.get(key, default) if isinstance(self.config, dict) else default
        try:
            num = int(val)
        except (TypeError, ValueError):
            num = default
        return max(min_v, min(max_v, num))

    def _build_rinnet_client(self) -> RinNetClient | None:
        protocol = self._cfg_str("rinnet_protocol", "game").lower()
        if protocol not in ("game", "portal"):
            logger.warning("rinnet_protocol 无效，已禁用 RinNET 查询。")
            return None
        default_url = "http://aqua.naominet.live" if protocol == "game" else "https://portal.naominet.live"
        base_url = self._cfg_str("rinnet_api_base", default_url)
        if not base_url:
            return None
        try:
            validate_rinnet_base_url(base_url, protocol=protocol)
        except RinNetError as exc:
            logger.warning("rinnet_api_base 配置不安全（将在请求时拒绝）：%s", exc)
        return RinNetClient(
            base_url=base_url,
            protocol=protocol,
            aimedb_port=self._cfg_int("rinnet_aimedb_port", 22345, 1, 65535),
            username=self._cfg_str("rinnet_username"),
            password=self._cfg_str("rinnet_password"),
            access_token=self._cfg_str("rinnet_access_token"),
            refresh_token=self._cfg_str("rinnet_refresh_token"),
            timeout=self._cfg_int("request_timeout", 15, 5, 60),
        )

    async def _do_refresh(self) -> dict:
        return await self.cache.refresh_all(
            client=self.client,
            enable_jp_diff=self._cfg_bool("enable_jp_diff", True),
            enable_chunirec_stats=self._cfg_bool("enable_chunirec_stats", True),
            warn_fn=lambda msg: logger.warning("otoge_stats: %s", msg),
        )

    def _schedule_jacket_sync(self) -> None:
        if not self._cfg_bool("jacket_auto_sync", True):
            return
        if self._jacket_task is None or self._jacket_task.done():
            self._jacket_task = asyncio.create_task(self._sync_jackets())

    async def _sync_jackets(self) -> None:
        # sync_all_jackets defaults to the six games with native artwork.
        while self._cfg_bool("jacket_auto_sync", True):
            catalog = self.cache.catalog
            try:
                session = await self.client._get_session()
                await sync_all_jackets(session, self.cache.data_dir, catalog)
            except Exception as exc:  # noqa: BLE001
                logger.warning("%s: jacket sync failed: %s", PLUGIN_NAME, exc)
            # A refresh may have published a newer catalog during the download.
            if catalog is self.cache.catalog:
                break

    async def _background_refresh_loop(self) -> None:
        try:
            hours = self._cfg_int("cache_refresh_hours", 24, 1, 168)
            if self.cache.needs_refresh(hours):
                summary = await self._do_refresh()
                logger.info(
                    "otoge_stats 后台曲库刷新完成：舞萌 %d 首，中二 %d 首，chunirec %d 条",
                    summary["maimai_songs"],
                    summary["chunithm_songs"],
                    summary["chunirec_records"],
                )
            self._schedule_jacket_sync()
            while True:
                hours = self._cfg_int("cache_refresh_hours", 24, 1, 168)
                await asyncio.sleep(hours * 3600)
                summary = await self._do_refresh()
                self._schedule_jacket_sync()
                await asyncio.to_thread(cleanup_jacket_cache, self.cache.data_dir)
                logger.info(
                    "otoge_stats 定时曲库刷新完成：舞萌 %d 首，中二 %d 首",
                    summary["maimai_songs"],
                    summary["chunithm_songs"],
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("otoge_stats 后台刷新循环异常退出：%s", f"{type(exc).__name__}: {exc}")

    async def terminate(self) -> None:
        """插件卸载时优雅取消后台任务并关闭 HTTP Session。"""
        tasks = [task for task in (self._bg_task, self._jacket_task) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await self.client.close()
        finally:
            if self.rinnet_client is not None:
                await self.rinnet_client.close()

    @filter.llm_tool(name="chumai_query_song")
    async def chumai_query_song(
        self,
        event: AstrMessageEvent,
        query: str,
        game: str = "auto",
        difficulty: str = "",
    ) -> str:
        """查询舞萌 DX、中二节奏或音击的歌曲定数、谱面、物量与版本；舞萌和中二另含国服/日服定数对照。

        当用户问某首歌定数多少、日服有没有升定数/降定数、是不是诈称或分奴曲、或者查询日服未在国服配信的新曲时调用。

        Args:
            query(string): 曲名、曲目别名（如“潘朵拉”“白潘”“葬花”）或曲目数字 ID。
            game(string): 游戏范围，可选 "auto"（跟随配置默认游戏）、"all"（同时检索舞萌/中二/音击）、"maimai"（舞萌）、"chunithm"（中二）、"ongeki"（音击），默认 "auto"。
            difficulty(string): 可选难度过滤，如 "mas"、"remas"、"ult"、"lunatic"、"exp"、"adv"、"bas"，留空返回全难度。
        """
        selected_game = game if game and game != "auto" else self._cfg_str("default_game", "auto")
        res = search_songs(
            catalog=self.cache.catalog,
            query=query,
            game=selected_game,
            difficulty=difficulty,
            limit=5,
        )
        return (
            f"{res}\n"
            "【回复口语规范】中二节奏分数省略后两三位（如 1007/10085/1009，严禁说「100.8万」），"
            "舞萌 DX 直接说达成率数字（如 99.5/100.45/100.5，严禁带「万」）；"
            "术语统一：SSS+ 叫「鸟加」、SSS 叫「鸟」、逆诈称叫「雅迪」。"
        )

    @staticmethod
    def _norm_game_key(game: str) -> str:
        g = str(game or "maimai").strip().lower()
        if g in ("chunithm", "chu", "chuni", "中二", "中二节奏"):
            return "chunithm"
        return "maimai"

    def _put_recent_profile(self, sender_id: str, game: str, card_data: dict) -> None:
        now = time.time()
        expired = [k for k, (ts, _) in self._recent_profiles.items() if (now - ts) > 600]
        for k in expired:
            self._recent_profiles.pop(k, None)
        while len(self._recent_profiles) >= 64:
            oldest_key = min(self._recent_profiles.items(), key=lambda item: item[1][0])[0]
            self._recent_profiles.pop(oldest_key, None)
        self._recent_profiles[(sender_id, self._norm_game_key(game))] = (now, card_data)

    def _get_recent_profile(self, sender_id: str, game: str) -> dict | None:
        key = (sender_id, self._norm_game_key(game))
        entry = self._recent_profiles.get(key)
        if not entry:
            return None
        ts, card_data = entry
        if (time.time() - ts) > 600:
            self._recent_profiles.pop(key, None)
            return None
        return card_data

    @filter.llm_tool(name="chumai_query_profile")
    async def chumai_query_profile(
        self,
        event: AstrMessageEvent,
        game: str = "maimai",
        friend_code: str = "",
    ) -> str:
        """查询玩家在落雪（LXNS）或水鱼查分器的舞萌 DX / 中二节奏 B50 实力画像，并直接返回文字版成绩总结。

        【调用铁律（防误触）】
        仅当用户明确提到舞萌/maimai/中二/chunithm/B50/B30/N20/S10/查分/Rating 等音游词，要求分析/总结成绩时才允许调用！
        日常说「评价一下某某群友/点评一下我」而未提舞萌或中二时严禁调用！
        【参数约束】
        仅当用户显式提供了 12–15 位落雪好友码时才填 `friend_code`；查发送者本人或只有 QQ 号时必须将 `friend_code` 留空，严禁把 QQ 号填入 `friend_code`。

        Args:
            game(string): 游戏类型，"maimai"（舞萌 DX）或 "chunithm"（中二节奏），默认 "maimai"。
            friend_code(string): 仅当用户显式提供了 12–15 位落雪好友码时才填写；查发送者本人或只有 QQ 号时必须留空（""），严禁把 QQ 号填入 `friend_code`（留空时会自动使用当前发言人 QQ 号并行查询落雪与水鱼）。
        """
        fc = str(friend_code or "").strip()
        msg_text = str(getattr(event, "message_str", "") or "")
        if not should_allow_profile_query(msg_text, fc):
            return "用户并未提及舞萌或中二音游成绩，只是在聊日常或群友，严禁查 B50，请按正常群聊直接回复。"

        lxns_token = self._cfg_str("developer_token", "")
        df_token = self._cfg_str("diving_fish_token", "")
        sender_id = str(event.get_sender_id() or "").strip()
        if fc and sender_id and fc == sender_id:
            fc = ""
        qq = "" if fc else sender_id
        g = str(game or "maimai").strip().lower()
        norm_game = self._norm_game_key(g)

        try:
            player, bests, source_note = await fetch_best_profile(
                client=self.client,
                game=g,
                qq=qq,
                friend_code=fc,
                lxns_token=lxns_token,
                df_token=df_token,
            )
            card_data = build_profile_card_data(
                norm_game, player, bests, catalog=self.cache.catalog, source_note=source_note
            )
            self._put_recent_profile(sender_id, norm_game, card_data)
            if norm_game == "chunithm":
                profile_summary = summarize_chunithm_profile(
                    player, bests, catalog=self.cache.catalog, source_note=source_note
                )
            else:
                profile_summary = summarize_maimai_profile(
                    player, bests, catalog=self.cache.catalog, source_note=source_note
                )

            return (
                f"{profile_summary}\n"
                "【回复口语规范】中二节奏分数省略后两三位（如 1007/10085/1009，严禁说「100.8万」）；"
                "舞萌 DX 直接说达成率数字（如 99.5/100.45/100.5，严禁带「万」）；"
                "术语统一：SSS+ 叫「鸟加」、SSS 叫「鸟」、逆诈称叫「雅迪」。"
            )
        except LxnsApiError as exc:
            return exc.message
        except Exception as exc:  # noqa: BLE001
            logger.warning("chumai_query_profile 查询异常：%s", type(exc).__name__)
            return f"查询玩家成绩时发生异常：{type(exc).__name__}"

    async def _resolve_chuni_rank_jackets(self, items: list[dict]) -> dict:
        jacket_map = {}
        if not items:
            return jacket_map
        catalog = self.cache.catalog
        song_ids = []
        missing_names = []
        for item in items:
            sid, name = item.get("song_id"), item.get("image_name")
            path = resolve_jacket_path(
                self.cache.data_dir, "chunithm", image_name=name, song_id=sid, catalog=catalog,
            )
            if path is not None:
                jacket_map[name or sid] = path
            if not has_hd_jacket(self.cache.data_dir, "chunithm", image_name=name, song_id=sid, catalog=catalog):
                if name:
                    missing_names.append(name)
                if sid is not None:
                    song_ids.append(sid)
        if song_ids or missing_names:
            session = await self.client._get_session()
            jacket_map.update(await ensure_jackets(
                session, self.cache.data_dir, "chunithm", song_ids,
                catalog=catalog, image_names=missing_names,
            ))
        await asyncio.to_thread(cleanup_jacket_cache, self.cache.data_dir)
        return jacket_map

    @filter.llm_tool(name="chumai_chuni_rate_rank")
    async def chumai_chuni_rate_rank(
        self,
        event: AstrMessageEvent,
        constant: str,
        metric: str = "sss_plus",
        order: str = "desc",
        limit: int = 0,
        difficulty: str = "",
    ) -> str:
        """查询中二节奏（CHUNITHM）日服指定定数或定数区间的鸟率/鸟加率排行榜，并渲染 Y2K 长图直接发图。

        当用户问「14+ 鸟加率排行」「14 鸟率前十」「13.4 最雅迪/最水/最难/最诈称的歌」「中二日服鸟率倒序排行」时调用。

        Args:
            constant(string): 必填，目标定数或等级区间。支持一位小数精准定数（如 "13.4"、"14.0"）、整数区间（如 "14" 代表 14.0–14.4）、加号区间（如 "14+" 代表 14.5–14.9）或区间（如 "14.7-14.9"）。
            metric(string): 排行指标，"sss_plus"（鸟加率，默认）或 "sss"（鸟率）。
            order(string): 排序方向，"desc"（正序：从高到低，第 1 名最雅迪/最高，默认）或 "asc"（倒序：从低到高，第 1 名最诈称/最低）。
            limit(number): 仅当用户原话明确指定具体数量（如「前20」「5首」）时填写，未指定时必须传 0 以遵守面板配置 chuni_rank_limit。
            difficulty(string): 可选难度过滤，如 "exp"、"mas"、"ult"，留空不过滤。
        """
        try:
            cfg_limit = self._cfg_int("chuni_rank_limit", 10, 3, 30)
            eff_limit = resolve_rank_limit(
                str(getattr(event, "message_str", "") or ""),
                int(limit or 0),
                cfg_limit,
            )
            rank_data = query_chuni_rate_rank(
                catalog=self.cache.catalog,
                constant_spec=constant,
                metric=metric,
                order=order,
                limit=eff_limit,
                difficulty=difficulty,
            )
            items = rank_data.get("items") or []
            jacket_map = await self._resolve_chuni_rank_jackets(items)

            cards_dir = self.cache.data_dir / "tmp_cards"
            await self._send_temp_card(
                event,
                render_chuni_rank_card,
                rank_data,
                cards_dir,
                jacket_map,
                self.cache.data_dir,
                self.cache.catalog,
            )

            if not items:
                return f"中二日服 {rank_data['constant_label']} 暂无符合条件的 chunirec 统计数据（已发送空榜提示图）。"

            metric_lbl = rank_data["metric_label"]
            other_lbl = "鸟率" if rank_data["metric"] == "sss_plus" else "鸟加率"
            lines = [
                f"中二日服 {rank_data['constant_label']} {metric_lbl}排行榜（{rank_data['order_label']}）长图已直接发出！",
                f"区间共 {rank_data['total_count']} 谱，中位数 {rank_data['median_rate']:.2f}%，榜首 {rank_data['top_rate']:.2f}%。",
                f"Top {len(items)} 明细：",
            ]
            for it in items:
                p_val = it["sss_plus_rate"] if rank_data["metric"] == "sss_plus" else it["sss_rate"]
                s_val = it["sss_rate"] if rank_data["metric"] == "sss_plus" else it["sss_plus_rate"]
                extra = []
                if it.get("artist"):
                    extra.append(str(it["artist"]))
                if it.get("bpm"):
                    extra.append(f"BPM {it['bpm']}")
                if it.get("combo"):
                    extra.append(f"{it['combo']}物量")
                extra.append(f"{it['players']}人")
                if it.get("aj_rate") is not None:
                    extra.append(f"AJ {it['aj_rate']:.1f}%")
                if it.get("fc_rate") is not None:
                    extra.append(f"FC {it['fc_rate']:.1f}%")
                s_val_str = f"{s_val:.2f}%" if s_val is not None else "—"
                lines.append(
                    f"#{it['rank']} {it['title']} [{it['diff']} {it['ds']:.1f}] | "
                    f"{metric_lbl} {p_val:.2f}% / {other_lbl} {s_val_str} | {' / '.join(extra)}"
                )
            lines.append(
                "请你顺着刚发出的排行榜长图，用奶汐自己的口吻简短补充/点评 1–2 句话即可，不要重复念完整列表。"
                "回复时务必遵守圈内口语规范：中二分数省略后两三位（如 1007/10085/1009，严禁说「100.8万」）；"
                "术语统一：SSS+ 叫「鸟加」、SSS 叫「鸟」、逆诈称叫「雅迪」（绝不出现 SSS+、SSS、逆诈称字样）。"
            )
            return "\n".join(lines)
        except ValueError as exc:
            return str(exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("chumai_chuni_rate_rank 查询或出图异常：%s", type(exc).__name__)
            return f"查询中二日服排行榜时发生异常：{type(exc).__name__}"

    @staticmethod
    def _mask_card_id(card_id: str) -> str:
        if len(card_id) >= 12:
            return f"{card_id[:4]}****{card_id[-4:]}"
        if len(card_id) >= 5:
            return f"{card_id[:2]}****{card_id[-2:]}"
        return "****"

    @filter.command("rinbind")
    async def cmd_rinbind(self, event: AstrMessageEvent, card_id: str = ""):
        sender_id = str(event.get_sender_id() or "").strip()
        if not sender_id:
            yield event.plain_result("无法识别当前用户，不能查询或修改绑定。")
            return
        try:
            if card_id:
                record = await asyncio.to_thread(self.binds.bind, sender_id, card_id)
                message = f"已绑定 RinNET：{self._mask_card_id(record['card_id'])}"
            else:
                bound = await asyncio.to_thread(self.binds.get_card_id, sender_id)
                message = (f"当前 RinNET 绑定：{self._mask_card_id(bound)}" if bound else
                           "尚未绑定 RinNET，请使用 /rinbind <卡号>。")
        except (OSError, json.JSONDecodeError, UnicodeError):
            message = "无法读取或保存 RinNET 绑定，请联系管理员。"
        except ValueError as exc:
            message = str(exc)
        yield event.plain_result(message)

    @staticmethod
    def _board_source(source: str) -> str | None:
        return {"": "all", "lx": "lx", "lxns": "lx", "df": "df", "divingfish": "df",
                "rin": "rin", "rinnet": "rin"}.get(source.strip().lower())

    async def _ensure_board_jackets(self, game, board, pools, catalog):
        try:
            cache_dir = self.cache.data_dir
            ids, names = set(), set()
            for pool in pools:
                for row in board.get(pool, []):
                    sid, name = row.get("song_id"), row.get("image_name")
                    if has_hd_jacket(cache_dir, game, image_name=name, song_id=sid, catalog=catalog):
                        continue
                    if name:
                        names.add(name)
                    if sid is not None:
                        ids.add(sid)
            if ids or names:
                session = await self.client._get_session()
                await ensure_jackets(session, cache_dir, game, ids, catalog=catalog, image_names=names)
        except Exception as exc:
            # 曲绘补拉是可选项；出图会为缺失曲绘自动使用占位图。
            logger.warning("%s 曲绘补拉失败：%s", game, type(exc).__name__)

    @staticmethod
    def _remove_temp_card(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("临时成绩图清理失败：%s", type(exc).__name__)

    async def _send_temp_card(self, event, renderer, *args):
        task = asyncio.create_task(asyncio.to_thread(renderer, *args))
        try:
            path = await asyncio.shield(task)
        except asyncio.CancelledError:
            # 线程无法取消，等它写完再清理，避免取消命令时遗留文件。
            def discard(done):
                if not done.cancelled() and done.exception() is None:
                    self._remove_temp_card(done.result())
            task.add_done_callback(discard)
            raise
        try:
            await event.send(event.image_result(str(path)))
        finally:
            self._remove_temp_card(path)

    async def _run_board_command(self, event, game, query, renderer, pools, source=None):
        try:
            qq = str(event.get_sender_id() or "").strip()
            binding = await asyncio.to_thread(self.binds.get, qq) if source in (None, "all", "rin") else None
            binding = binding or {}
            catalog = self.cache.catalog
            params = dict(rin_card_id=binding.get("card_id", ""), rinnet_client=self.rinnet_client,
                          catalog=catalog, user_rin_token=binding.get("access_token"))
            if source is not None:
                params.update(source_mode=source, qq=qq, lxns_client=self.client,
                              lxns_token=self._cfg_str("developer_token"), df_token=self._cfg_str("diving_fish_token"))
            board = await query(**params)
            await self._ensure_board_jackets(game, board, pools, catalog)
            await self._send_temp_card(event, renderer, board, self.cache.data_dir / "tmp_cards",
                                       self.cache.data_dir, catalog)
        except (BoardQueryError, RinNetError) as exc:
            return str(exc)
        except Exception as exc:
            logger.warning("%s 榜单查询或出图失败：%s", game, type(exc).__name__)
            return "查询或生成成绩图失败，请稍后重试。"
        return None

    @filter.command("mai")
    async def cmd_mai(self, event: AstrMessageEvent, source: str = ""):
        mode = self._board_source(source)
        if mode is None:
            yield event.plain_result("用法：/mai [lx|df|rin]")
            return
        error = await self._run_board_command(event, "maimai", query_maimai_board, render_maimai_b50_card,
                                              ("b35", "b15"), mode)
        if error is None:
            return
        yield event.plain_result(error)

    @filter.command("chu")
    async def cmd_chu(self, event: AstrMessageEvent, source: str = ""):
        mode = self._board_source(source)
        if mode is None:
            yield event.plain_result("用法：/chu [lx|df|rin]")
            return
        error = await self._run_board_command(event, "chunithm", query_chunithm_board, render_chuni_b30_card,
                                              ("b30", "n20"), mode)
        if error is None:
            return
        yield event.plain_result(error)

    @staticmethod
    def _extract_cmd_args(event: AstrMessageEvent, cmd_names: tuple[str, ...], raw_args: str = "") -> str:
        msg = str(getattr(event, "message_str", "") or "").strip()
        if msg:
            stripped = msg.lstrip("/／").strip()
            parts = stripped.split(maxsplit=1)
            if parts and parts[0].lower() in cmd_names:
                return parts[1].strip() if len(parts) > 1 else ""
        return str(raw_args or "").strip()

    async def _run_chuni_rank_command(
        self,
        event: AstrMessageEvent,
        raw_args: str,
        *,
        cmd_names: tuple[str, ...],
        default_metric: str,
        usage_hint: str,
    ) -> str | None:
        args_text = self._extract_cmd_args(event, cmd_names, raw_args)
        if not args_text:
            return usage_hint
        try:
            cfg_limit = self._cfg_int("chuni_rank_limit", 10, 3, 30)
            parsed = parse_chuni_rank_args(
                args_text,
                default_metric=default_metric,
                default_limit=cfg_limit,
                allow_metric_override=True,
            )
            rank_data = query_chuni_rate_rank(
                catalog=self.cache.catalog,
                constant_spec=parsed["constant"],
                metric=parsed["metric"],
                order=parsed["order"],
                limit=parsed["limit"],
                difficulty=parsed["difficulty"],
            )
            jacket_map = await self._resolve_chuni_rank_jackets(rank_data.get("items") or [])
            await self._send_temp_card(
                event,
                render_chuni_rank_card,
                rank_data,
                self.cache.data_dir / "tmp_cards",
                jacket_map,
                self.cache.data_dir,
                self.cache.catalog,
            )
        except ValueError as exc:
            return f"{exc}\n{usage_hint}"
        except Exception as exc:  # noqa: BLE001
            logger.warning("chunithm 鸟率排行榜出图失败：%s", type(exc).__name__)
            return "查询或生成中二鸟率排行榜失败，请稍后重试。"
        return None

    @filter.command("鸟率")
    async def cmd_chuni_sss_rank(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_chuni_rank_command(
            event,
            raw_args,
            cmd_names=("鸟率",),
            default_metric="sss",
            usage_hint="用法：/鸟率 <定数> [最高|最低] [exp|mas|ult] [数量]\n示例：/鸟率 14.7、/鸟率 14+ 最高 15、/鸟率 14.7-14.9 最低 ult",
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.command("鸟加率")
    async def cmd_chuni_sss_plus_rank(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_chuni_rank_command(
            event,
            raw_args,
            cmd_names=("鸟加率",),
            default_metric="sss_plus",
            usage_hint="用法：/鸟加率 <定数> [最高|最低] [exp|mas|ult] [数量]\n示例：/鸟加率 14.7、/鸟加率 14+ 最高 15、/鸟加率 14.7-14.9 最低 mas",
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.command("churank")
    async def cmd_chuni_rank(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_chuni_rank_command(
            event,
            raw_args,
            cmd_names=("churank",),
            default_metric="sss",
            usage_hint="用法：/churank <定数> [sss|sss+] [高|低] [exp|mas|ult] [数量]\n示例：/churank 14.7、/churank 14+ sss+ 高 15、/churank 14.7-14.9 sss 低",
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.command("geki")
    async def cmd_geki(self, event: AstrMessageEvent, source: str = ""):
        if source.strip().lower() not in ("", "rin", "rinnet"):
            yield event.plain_result("音击目前仅支持 RinNET 数据源，请直接使用 `/geki` 查询。")
            return
        error = await self._run_board_command(event, "ongeki", query_ongeki_board, render_ongeki_b110_card,
                                              ("n10", "b50", "p50"))
        if error is None:
            return
        yield event.plain_result(error)

    async def _ensure_song_info_jacket(self, game: str, song_info: dict) -> None:
        if game in NO_COVER_GAMES:
            return
        try:
            cache_dir = self.cache.data_dir
            catalog = self.cache.catalog
            sid = song_info.get("id")
            name = str(song_info.get("image_name") or "").strip()
            if has_hd_jacket(cache_dir, game, image_name=name, song_id=sid, catalog=catalog):
                return
            if not name and sid is None:
                return
            session = await self.client._get_session()
            await ensure_jackets(
                session,
                cache_dir,
                game,
                [sid] if sid is not None else (),
                catalog=catalog,
                image_names=[name] if name else None,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s 单曲曲绘补拉失败：%s", game, type(exc).__name__)

    async def _run_song_info_command(
        self,
        event: AstrMessageEvent,
        game: str,
        raw_args: str,
        *,
        cmd_name: str,
        game_label: str,
        aliases: tuple[str, ...] = (),
    ) -> str | None:
        args_text = self._extract_cmd_args(event, (cmd_name, *aliases), raw_args)
        if not args_text:
            return f"用法：/{cmd_name} <曲名/别名/ID>"
        try:
            cards = resolve_song_info_cards(self.cache.catalog, args_text, game=game, strict=False)
            if not cards:
                return f"在{game_label}曲库中未找到与「{args_text}」匹配的曲目。"
            card_info = cards[0]
            await self._ensure_song_info_jacket(game, card_info)
            await self._send_temp_card(
                event,
                render_song_info_card,
                card_info,
                self.cache.data_dir / "tmp_cards",
                self.cache.data_dir,
                self.cache.catalog,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s 单曲查歌出图失败：%s", game, type(exc).__name__)
            return f"生成{game_label}单曲信息卡失败，请稍后重试。"
        return None

    @filter.command("maiinfo")
    async def cmd_maiinfo(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_song_info_command(
            event, "maimai", raw_args, cmd_name="maiinfo", game_label="舞萌DX"
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.command("chuinfo")
    async def cmd_chuinfo(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_song_info_command(
            event, "chunithm", raw_args, cmd_name="chuinfo", game_label="中二节奏"
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.command("gekiinfo")
    async def cmd_gekiinfo(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_song_info_command(
            event, "ongeki", raw_args, cmd_name="gekiinfo", game_label="音击"
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.command("sdvxinfo", alias={"svinfo"})
    async def cmd_sdvxinfo(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_song_info_command(
            event, "sdvx", raw_args, cmd_name="sdvxinfo", game_label=EXTRA_LABELS["sdvx"], aliases=("svinfo",)
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.command("jbinfo")
    async def cmd_jbinfo(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_song_info_command(
            event, "jubeat", raw_args, cmd_name="jbinfo", game_label=EXTRA_LABELS["jubeat"]
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.command("gcinfo")
    async def cmd_gcinfo(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_song_info_command(
            event, "gc", raw_args, cmd_name="gcinfo", game_label=EXTRA_LABELS["gc"]
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.command("taikoinfo")
    async def cmd_taikoinfo(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_song_info_command(
            event, "taiko", raw_args, cmd_name="taikoinfo", game_label=EXTRA_LABELS["taiko"]
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.command("iidxinfo")
    async def cmd_iidxinfo(self, event: AstrMessageEvent, raw_args: str = ""):
        error = await self._run_song_info_command(
            event, "iidx", raw_args, cmd_name="iidxinfo", game_label=EXTRA_LABELS["iidx"]
        )
        if error is not None:
            yield event.plain_result(error)

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_what_song_query(self, event: AstrMessageEvent):
        is_private_fn = getattr(event, "is_private_chat", None)
        is_private = bool(is_private_fn()) if callable(is_private_fn) else False
        is_wake = bool(getattr(event, "is_at_or_wake_command", False))
        if not is_private and not is_wake:
            return

        msg = str(getattr(event, "message_str", "") or "").strip()
        if not msg or msg.startswith(("/", "／")):
            return

        try:
            parsed = parse_what_song_query(msg)
            if parsed is None:
                return

            query, game = parsed
            cards = resolve_song_info_cards(self.cache.catalog, query, game=game, strict=True)
            if not cards:
                if game is not None:
                    game_label = {"maimai": "舞萌DX", "chunithm": "中二节奏", "ongeki": "音击", **EXTRA_LABELS}.get(game, game)
                    await event.send(event.plain_result(f"在{game_label}曲库中未找到与「{query}」匹配的曲目。"))
                    stop_fn = getattr(event, "stop_event", None)
                    if callable(stop_fn):
                        stop_fn()
                return

            await asyncio.gather(*(self._ensure_song_info_jacket(info["game"], info) for info in cards))
            composite = game is None and len(cards) >= 2
            await self._send_temp_card(
                event,
                render_song_info_composite if composite else render_song_info_card,
                cards if composite else cards[0],
                self.cache.data_dir / "tmp_cards",
                self.cache.data_dir,
                self.cache.catalog,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("自然语言查歌处理失败：%s", type(exc).__name__)
            return

        stop_fn = getattr(event, "stop_event", None)
        if callable(stop_fn):
            stop_fn()

    @filter.command("音游帮助", alias={"击中萌帮助"})
    async def cmd_help(self, event: AstrMessageEvent):
        try:
            await self._send_temp_card(event, render_help_card, self.cache.data_dir / "tmp_cards")
            return
        except Exception as exc:
            logger.warning("指令帮助出图失败：%s", type(exc).__name__)
            yield event.plain_result("生成指令帮助图失败，请稍后重试。")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("refresh", alias={"chumai_refresh"})
    async def cmd_refresh(self, event: AstrMessageEvent):
        """管理员手动立即刷新八游多源曲库缓存。"""
        yield event.plain_result("正在刷新八游多源曲库缓存，请稍候…")
        summary = await self._do_refresh()
        self._schedule_jacket_sync()
        err_cnt = len(summary["errors"])
        err_tip = f"；失败 {err_cnt} 项（已保留旧缓存）：{', '.join(summary['errors'].keys())}" if err_cnt else ""
        alias_stats = summary.get("alias_stats") or {}
        alias_tip = (
            f"（别名覆盖：舞萌 {(alias_stats.get('maimai') or {}).get('songs', 0)} / "
            f"中二 {(alias_stats.get('chunithm') or {}).get('songs', 0)} / "
            f"音击 {(alias_stats.get('ongeki') or {}).get('songs', 0)} 首）"
            if alias_stats
            else ""
        )
        extra_tip = "，".join(f"{EXTRA_LABELS[g]} {summary.get(f'{g}_songs', 0)} 首" for g in SONG_INFO_EXTRA_GAMES)
        yield event.plain_result(
            f"曲库刷新完成：舞萌 {summary['maimai_songs']} 首，中二 {summary['chunithm_songs']} 首，"
            f"音击 {summary['ongeki_songs']} 首{alias_tip}，{extra_tip}，chunirec 统计 {summary['chunirec_records']} 条{err_tip}。"
        )
