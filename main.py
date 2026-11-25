# -*- coding: utf-8 -*-
"""AstrBot 插件主入口：舞萌 DX 与中二节奏查歌及玩家 B50 实力画像。"""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools, register
from astrbot.core.config.astrbot_config import AstrBotConfig

from .core.cache import ChumaiCache
from .core.jackets import cleanup_jacket_cache, ensure_jackets
from .core.leaderboard import query_chuni_rate_rank, resolve_rank_limit
from .core.lxns_client import ChumaiHttpClient, LxnsApiError, fetch_best_profile
from .core.query import (
    build_profile_card_data,
    search_songs,
    summarize_chunithm_profile,
    summarize_maimai_profile,
)
from .core.render import render_chuni_rank_card, render_review_card
from .core.roast_llm import generate_sunny_roast

PLUGIN_NAME = "astrbot_plugin_chumai_stats"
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
    "舞萌 DX 与中二节奏多源查歌（含日服升降定数/诈称判定）及玩家 B50 实力画像",
    PLUGIN_VERSION,
)
class ChumaiStatsPlugin(Star):
    """舞萌中二音游情报与锐评插件主类（薄壳）。"""

    def __init__(self, context: Context, config: AstrBotConfig) -> None:
        super().__init__(context)
        self.config = config
        data_dir = Path(StarTools.get_data_dir(PLUGIN_NAME))
        self.cache = ChumaiCache(data_dir)
        loaded = self.cache.load_from_disk(
            enable_jp_diff=self._cfg_bool("enable_jp_diff", True),
            enable_chunirec_stats=self._cfg_bool("enable_chunirec_stats", True),
        )
        logger.info(
            "chumai_stats 已从本地缓存加载：舞萌 %d 首，中二 %d 首",
            loaded["maimai"],
            loaded["chunithm"],
        )

        self.client = ChumaiHttpClient(timeout=self._cfg_int("request_timeout", 15, 5, 60))
        self._recent_profiles: dict[tuple[str, str], tuple[float, dict]] = {}
        self._bg_task: asyncio.Task | None = None
        self._ensure_bg_task()

    def _ensure_bg_task(self) -> None:
        if self._bg_task is not None and not self._bg_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
            self._bg_task = loop.create_task(self._background_refresh_loop())
        except RuntimeError:
            logger.debug("chumai_stats 初始化时未检测到运行中事件循环，将在 initialize 中启动后台任务")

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

    async def _do_refresh(self) -> dict:
        return await self.cache.refresh_all(
            client=self.client,
            enable_jp_diff=self._cfg_bool("enable_jp_diff", True),
            enable_chunirec_stats=self._cfg_bool("enable_chunirec_stats", True),
            warn_fn=lambda msg: logger.warning("chumai_stats: %s", msg),
        )

    async def _background_refresh_loop(self) -> None:
        try:
            hours = self._cfg_int("cache_refresh_hours", 24, 1, 168)
            if self.cache.needs_refresh(hours):
                summary = await self._do_refresh()
                logger.info(
                    "chumai_stats 后台曲库刷新完成：舞萌 %d 首，中二 %d 首，chunirec %d 条",
                    summary["maimai_songs"],
                    summary["chunithm_songs"],
                    summary["chunirec_records"],
                )
            while True:
                hours = self._cfg_int("cache_refresh_hours", 24, 1, 168)
                await asyncio.sleep(hours * 3600)
                summary = await self._do_refresh()
                await asyncio.to_thread(cleanup_jacket_cache, self.cache.data_dir)
                logger.info(
                    "chumai_stats 定时曲库刷新完成：舞萌 %d 首，中二 %d 首",
                    summary["maimai_songs"],
                    summary["chunithm_songs"],
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("chumai_stats 后台刷新循环异常退出：%s", exc)

    async def terminate(self) -> None:
        """插件卸载时优雅取消后台任务并关闭 HTTP Session。"""
        if self._bg_task is not None and not self._bg_task.done():
            self._bg_task.cancel()
            try:
                await self._bg_task
            except asyncio.CancelledError:
                pass
        await self.client.close()

    @filter.llm_tool(name="chumai_query_song")
    async def chumai_query_song(
        self,
        event: AstrMessageEvent,
        query: str,
        game: str = "auto",
        difficulty: str = "",
    ) -> str:
        """查询舞萌 DX（maimai）或中二节奏（CHUNITHM）歌曲定数、日服升降定数、物量、谱师与诈称/逆诈称评价。

        当用户问某首歌定数多少、日服有没有升定数/降定数、是不是诈称或分奴曲、或者查询日服未在国服配信的新曲时调用。

        Args:
            query(string): 曲名、曲目别名（如“潘朵拉”“白潘”“葬花”）或曲目数字 ID。
            game(string): 游戏范围，可选 "auto"（自动）、"maimai"（舞萌）、"chunithm"（中二），默认 "auto"。
            difficulty(string): 可选难度过滤，如 "mas"、"remas"、"ult"、"exp"、"adv"、"bas"，留空返回全难度。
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
        """查询玩家在落雪（LXNS）或水鱼查分器的舞萌 DX / 中二节奏 B50 实力画像，并自动生成 Sunny 风格锐评与 Risograph 分析长图直接发图。

        【调用铁律（防误触）】
        仅当用户明确提到舞萌/maimai/中二/chunithm/B50/B30/N20/S10/查分/Rating 等音游词，要求锐评/分析/总结成绩时才允许调用！
        日常说「锐评一下某某群友/锐评一下我」而未提舞萌或中二时严禁调用！
        【参数约束】
        仅当用户显式提供了 12–15 位落雪好友码时才填 `friend_code`；查发送者本人或只有 QQ 号时必须将 `friend_code` 留空，严禁把 QQ 号填入 `friend_code`。

        Args:
            game(string): 游戏类型，"maimai"（舞萌 DX）或 "chunithm"（中二节奏），默认 "maimai"。
            friend_code(string): 仅当用户显式提供了 12–15 位落雪好友码时才填写；查发送者本人或只有 QQ 号时必须留空（""），严禁把 QQ 号填入 `friend_code`（留空时会自动使用当前发言人 QQ 号并行查询落雪与水鱼）。
        """
        fc = str(friend_code or "").strip()
        msg_text = str(getattr(event, "message_str", "") or "")
        if not should_allow_profile_query(msg_text, fc):
            return "用户并未提及舞萌或中二音游成绩，只是在聊日常/锐评群友，严禁查 B50，请按正常群聊直接回复。"

        lxns_token = self._cfg_str("developer_token", "")
        df_token = self._cfg_str("diving_fish_token", "")
        sender_id = str(event.get_sender_id() or "").strip()
        if fc and sender_id and fc == sender_id:
            fc = ""
        qq = "" if fc else sender_id
        g = str(game or "maimai").strip().lower()
        norm_game = self._norm_game_key(g)

        img_path: Path | None = None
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

            song_ids = [
                it.get("raw_song_id") or it.get("song_id")
                for sec in (card_data.get("sections") or [])
                for it in (sec.get("items") or [])
                if it.get("raw_song_id") or it.get("song_id")
            ]

            async def _fetch_jackets() -> dict[int, Path] | None:
                if not song_ids:
                    return None
                session = await self.client._get_session()
                jmap = await ensure_jackets(session, self.cache.data_dir, norm_game, song_ids)
                await asyncio.to_thread(cleanup_jacket_cache, self.cache.data_dir)
                return jmap

            roast_pid = self._cfg_str("roast_provider_id", "")
            jacket_map, roast_res = await asyncio.gather(
                _fetch_jackets(),
                generate_sunny_roast(
                    self.context,
                    roast_pid,
                    norm_game,
                    profile_summary,
                    card_data,
                ),
            )

            cards_dir = self.cache.data_dir / "tmp_cards"
            img_path = await asyncio.to_thread(
                render_review_card,
                roast_res["title"],
                roast_res["roast"],
                norm_game,
                cards_dir,
                card_data,
                roast_res["summary"],
                jacket_map,
            )
            await event.send(event.image_result(str(img_path)))
            return (
                f"锐评分析长图已直接发出！总结：{roast_res['summary']}；"
                f"正文摘录：{roast_res['roast'][:260]}。"
                "请你顺着这张刚发出的图，用奶汐自己的口吻简短补充/吐槽 1–2 句话即可，不要重复念稿。"
                "回复时务必遵守圈内口语习惯：中二用 1007/10085/1009 省略后两三位、严禁说「100.8万」；"
                "舞萌用 99.5/100.45/100.5 直接说数字、严禁带「万」；SSS+ 叫「鸟加」、SSS 叫「鸟」、逆诈称叫「雅迪」。"
            )
        except LxnsApiError as exc:
            return exc.message
        except Exception as exc:  # noqa: BLE001
            logger.warning("chumai_query_profile 查询或出图异常：%s", type(exc).__name__)
            return f"查询玩家成绩时发生异常：{type(exc).__name__}"
        finally:
            if img_path is not None:
                try:
                    img_path.unlink(missing_ok=True)
                except OSError:
                    pass

    @filter.llm_tool(name="chumai_render_review_card")
    async def chumai_render_review_card(
        self,
        event: AstrMessageEvent,
        title: str,
        markdown_body: str,
        game: str = "maimai",
        summary: str = "",
    ) -> str:
        """将舞萌 DX / 中二节奏 B50 锐评报告渲染成高清分析长图并直接发送到群聊。

        仅用于自定义卡片渲染；chumai_query_profile 已自动生成 Sunny 锐评并直接发图，调用 chumai_query_profile 后严禁重复调用本工具！

        Args:
            title(string): 卡片标题，固定用「舞萌 DX B50 锐评」或「中二节奏 B30+N20 锐评」，严禁带玩家昵称或 ID。
            markdown_body(string): Markdown 格式的锐评正文，支持 #/##/### 标题、- 列表、**粗体**、==批注红重点==、<r>重点</r>、> 引用、--- 分割线。
            game(string): 游戏标识，"maimai"（舞萌 DX）或 "chunithm"（中二节奏），默认 "maimai"。
            summary(string): 可选的一句话神总结（≤35 字），展示在底部蓝框内。
        """
        img_path: Path | None = None
        try:
            norm_game = self._norm_game_key(game)
            sender_id = str(event.get_sender_id() or "").strip()
            card_data = self._get_recent_profile(sender_id, norm_game)

            jacket_map = None
            if card_data is not None:
                song_ids = [
                    it.get("raw_song_id") or it.get("song_id")
                    for sec in (card_data.get("sections") or [])
                    for it in (sec.get("items") or [])
                    if it.get("raw_song_id") or it.get("song_id")
                ]
                session = await self.client._get_session()
                jacket_map = await ensure_jackets(session, self.cache.data_dir, norm_game, song_ids)
                await asyncio.to_thread(cleanup_jacket_cache, self.cache.data_dir)

            cards_dir = self.cache.data_dir / "tmp_cards"
            img_path = await asyncio.to_thread(
                render_review_card,
                title,
                markdown_body,
                norm_game,
                cards_dir,
                card_data,
                summary,
                jacket_map,
            )
            await event.send(event.image_result(str(img_path)))
            return "锐评卡片图片已成功发送给群友，你只需用 1-2 句简短口语收尾即可，不要把正文文字再重复发一遍。"
        except Exception as exc:  # noqa: BLE001
            logger.warning("chumai_render_review_card 渲染或发送异常：%s", exc)
            return f"锐评卡片生成失败：{type(exc).__name__}，请直接用精简文字回复。"
        finally:
            if img_path is not None:
                try:
                    img_path.unlink(missing_ok=True)
                except OSError:
                    pass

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
        """查询中二节奏（CHUNITHM）日服指定定数或定数区间的鸟率/鸟加率排行榜，并渲染 Risograph 长图直接发图。

        当用户问「14+ 鸟加率排行」「14 鸟率前十」「13.4 最雅迪/最水/最难/最诈称的歌」「中二日服鸟率倒序排行」时调用。

        Args:
            constant(string): 必填，目标定数或等级区间。支持一位小数精准定数（如 "13.4"、"14.0"）、整数区间（如 "14" 代表 14.0–14.4）或加号区间（如 "14+" 代表 14.5–14.9）。
            metric(string): 排行指标，"sss_plus"（鸟加率，默认）或 "sss"（鸟率）。
            order(string): 排序方向，"desc"（正序：从高到低，第 1 名最雅迪/最高，默认）或 "asc"（倒序：从低到高，第 1 名最诈称/最低）。
            limit(number): 仅当用户原话明确指定具体数量（如「前20」「5首」）时填写，未指定时必须传 0 以遵守面板配置 chuni_rank_limit。
            difficulty(string): 可选难度过滤，如 "exp"、"mas"、"ult"，留空不过滤。
        """
        img_path: Path | None = None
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
            song_ids = [it.get("song_id") for it in items if it.get("song_id")]
            jacket_map = None
            if song_ids:
                session = await self.client._get_session()
                jacket_map = await ensure_jackets(session, self.cache.data_dir, "chunithm", song_ids)
                await asyncio.to_thread(cleanup_jacket_cache, self.cache.data_dir)

            cards_dir = self.cache.data_dir / "tmp_cards"
            img_path = await asyncio.to_thread(
                render_chuni_rank_card,
                rank_data,
                cards_dir,
                jacket_map,
            )
            await event.send(event.image_result(str(img_path)))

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
                lines.append(
                    f"#{it['rank']} {it['title']} [{it['diff']} {it['ds']:.1f}] | "
                    f"{metric_lbl} {p_val:.2f}% / {other_lbl} {s_val:.2f}% | {' / '.join(extra)}"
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
        finally:
            if img_path is not None:
                try:
                    img_path.unlink(missing_ok=True)
                except OSError:
                    pass

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("chumai_refresh")
    async def cmd_refresh(self, event: AstrMessageEvent):
        """管理员手动立即刷新舞萌/中二多源曲库缓存。"""
        yield event.plain_result("正在刷新舞萌/中二多源曲库缓存（落雪/水鱼/otoge-db/chunirec），请稍候…")
        summary = await self._do_refresh()
        err_cnt = len(summary["errors"])
        err_tip = f"；失败 {err_cnt} 项（已保留旧缓存）：{', '.join(summary['errors'].keys())}" if err_cnt else ""
        yield event.plain_result(
            f"曲库刷新完成：舞萌 {summary['maimai_songs']} 首，中二 {summary['chunithm_songs']} 首，"
            f"chunirec 统计 {summary['chunirec_records']} 条{err_tip}。"
        )
