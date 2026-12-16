# -*- coding: utf-8 -*-
"""异步 HTTP 客户端：拉取落雪、水鱼、otoge-db、chunirec 公开数据源及落雪玩家成绩接口。"""

from __future__ import annotations

import asyncio
import re
import urllib.parse
from typing import Any

import aiohttp

from .extra_catalog import EXTRA_GAMES
from .iidx_catalog import IIDX_TACHI_FILES

ARCADE_COVER_BASE = "https://dp4p6x0xfi5o9.cloudfront.net"

LXNS_BASE = "https://maimai.lxns.net/api/v0"
SEGA_TACHI_SOURCES = {
    "ongeki": ("tachi_ongeki_songs", "tachi_ongeki_charts"),
    "chunithm": ("tachi_chu_songs", "tachi_chu_charts"),
    "maimai": ("tachi_mai_songs", "tachi_mai_charts"),
}
_SEGA_TACHI_FILES = {
    key: f"{kind}-{name}.json"
    for game, name in (("ongeki", "ongeki"), ("chunithm", "chunithm"), ("maimai", "maimaidx"))
    for key, kind in zip(SEGA_TACHI_SOURCES[game], ("songs", "charts"))
}
URLS = {
    **{key: f"https://fastly.jsdelivr.net/gh/zkldi/Tachi@main/db/seeds/{name}"
       for key, name in (IIDX_TACHI_FILES | _SEGA_TACHI_FILES).items()},
    "iidx_textage_titles": "https://textage.cc/score/titletbl.js",
    "iidx_textage_data": "https://textage.cc/score/datatbl.js",
    "lxns_mai_songs": f"{LXNS_BASE}/maimai/song/list?notes=true",
    "lxns_mai_aliases": f"{LXNS_BASE}/maimai/alias/list",
    "yuzu_mai_aliases": "https://www.yuzuchan.moe/api/maimaidx/maimaidxalias",
    "gcm_mai_aliases_en": "https://fastly.jsdelivr.net/gh/lomotos10/GCM-bot@main/data/aliases/en/maimai.tsv",
    "gcm_mai_aliases_ja": "https://fastly.jsdelivr.net/gh/lomotos10/GCM-bot@main/data/aliases/ja/maimai.tsv",
    "lxns_chu_songs": f"{LXNS_BASE}/chunithm/song/list",
    "lxns_chu_aliases": f"{LXNS_BASE}/chunithm/alias/list",
    "community_chu_aliases": "https://fastly.jsdelivr.net/gh/AmethystTim/chunithm-alias@master/alias.json",
    "gcm_chu_aliases_en": "https://fastly.jsdelivr.net/gh/lomotos10/GCM-bot@main/data/aliases/en/chuni.tsv",
    "gcm_chu_aliases_ja": "https://fastly.jsdelivr.net/gh/lomotos10/GCM-bot@main/data/aliases/ja/chuni.tsv",
    "gcm_geki_aliases_en": "https://fastly.jsdelivr.net/gh/lomotos10/GCM-bot@main/data/aliases/en/ongeki.tsv",
    "gcm_geki_aliases_ja": "https://fastly.jsdelivr.net/gh/lomotos10/GCM-bot@main/data/aliases/ja/ongeki.tsv",
    "df_mai_stats": "https://www.diving-fish.com/api/maimaidxprober/chart_stats",
    "df_chu_music": "https://www.diving-fish.com/api/chunithmprober/music_data",
    "df_mai_player": "https://www.diving-fish.com/api/maimaidxprober/query/player",
    "df_chu_player": "https://www.diving-fish.com/api/chunithmprober/query/player",
    "otoge_mai": "https://otoge-db.net/maimai/data/music-ex.json",
    "otoge_chu": "https://otoge-db.net/chunithm/data/music-ex.json",
    "chunirec_exp": "https://chunirec.net/stat/records/exp",
    "chunirec_mas": "https://chunirec.net/stat/records/mas",
    "chunirec_ult": "https://chunirec.net/stat/records/ult",
    # zetaraku/arcade-songs 统一主曲库及原尺寸曲绘源
    "arcade_mai": "https://dp4p6x0xfi5o9.cloudfront.net/maimai/data.json",
    "arcade_chu": "https://dp4p6x0xfi5o9.cloudfront.net/chunithm/data.json",
    "arcade_geki": f"{ARCADE_COVER_BASE}/ongeki/data.json",
    **{f"arcade_{game}": f"{ARCADE_COVER_BASE}/{game}/data.json" for game in EXTRA_GAMES},
    **{f"tachi_{game}": f"https://fastly.jsdelivr.net/gh/zkldi/Tachi@main/db/seeds/songs-{game}.json"
       for game in ("sdvx", "jubeat")},
    "taiko_wiki": "https://taiko.wiki/api/song",
    "taiko_ese_aliases": "https://fastly.jsdelivr.net/gh/OurTaiko/ESEHelper@master/alias.json",
}

FALLBACK_URLS: dict[str, str] = {
    **{key: f"https://raw.githubusercontent.com/zkldi/Tachi/main/db/seeds/{name}"
       for key, name in IIDX_TACHI_FILES.items()},
    "gcm_mai_aliases_en": "https://raw.githubusercontent.com/lomotos10/GCM-bot/main/data/aliases/en/maimai.tsv",
    "gcm_mai_aliases_ja": "https://raw.githubusercontent.com/lomotos10/GCM-bot/main/data/aliases/ja/maimai.tsv",
    "community_chu_aliases": "https://raw.githubusercontent.com/AmethystTim/chunithm-alias/master/alias.json",
    "gcm_chu_aliases_en": "https://raw.githubusercontent.com/lomotos10/GCM-bot/main/data/aliases/en/chuni.tsv",
    "gcm_chu_aliases_ja": "https://raw.githubusercontent.com/lomotos10/GCM-bot/main/data/aliases/ja/chuni.tsv",
    "gcm_geki_aliases_en": "https://raw.githubusercontent.com/lomotos10/GCM-bot/main/data/aliases/en/ongeki.tsv",
    "gcm_geki_aliases_ja": "https://raw.githubusercontent.com/lomotos10/GCM-bot/main/data/aliases/ja/ongeki.tsv",
}

MIRROR_URLS = {
    key: (URLS[key].replace("fastly.jsdelivr.net", "cdn.jsdelivr.net"), raw)
    for key, raw in {
        **{key: f"https://raw.githubusercontent.com/zkldi/Tachi/main/db/seeds/{name}"
           for key, name in _SEGA_TACHI_FILES.items()},
        "tachi_sdvx": "https://raw.githubusercontent.com/zkldi/Tachi/main/db/seeds/songs-sdvx.json",
        "tachi_jubeat": "https://raw.githubusercontent.com/zkldi/Tachi/main/db/seeds/songs-jubeat.json",
        "taiko_ese_aliases": "https://raw.githubusercontent.com/OurTaiko/ESEHelper/master/alias.json",
    }.items()
}

# 部分 CDN 会拒绝非浏览器 UA，统一使用标准浏览器标识
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS = {
    "User-Agent": BROWSER_USER_AGENT,
    "Accept": "application/json,text/html,image/*,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate",
}


class LxnsApiError(Exception):
    """落雪 API 或网络请求失败时的可读中文异常。"""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


_QQ_LIKE_RE = re.compile(r"\d{5,11}")


def _map_lxns_status(status: int, game_label: str) -> str:
    if status == 400:
        return (
            f"落雪{game_label}查询参数有误（400）：可能因好友码格式有误或误传入了 QQ 号"
            "（落雪好友码通常为 12–15 位，查本人请留空 friend_code）。"
        )
    if status == 401:
        return "落雪 Developer Token 无效或未正确配置，请在插件设置中检查 developer_token。"
    if status == 403:
        return f"该玩家未在落雪咖啡屋开启「允许第三方获取{game_label}成绩」授权，无法读取成绩。"
    if status == 404:
        return f"未在落雪咖啡屋查到该 QQ 或好友码对应的{game_label}绑定记录。"
    if status == 429:
        return "落雪 API 请求过于频繁触发限流（429），请稍后再试。"
    return f"落雪 API 返回异常状态码 {status}，请稍后再试。"


def _map_df_status(status: int, game_label: str) -> str:
    if status == 400:
        return f"未在水鱼查分器查到该 QQ 对应的{game_label}玩家记录，或请求参数有误。"
    if status == 401:
        return "水鱼 Developer Token 无效，请在插件设置中检查 diving_fish_token。"
    if status == 403:
        return f"该玩家在水鱼查分器设置了隐私，拒绝公开{game_label}成绩。"
    if status == 404:
        return f"未在水鱼查分器查到该 QQ 对应的{game_label}玩家记录。"
    if status == 429:
        return "水鱼查分器请求过于频繁触发限流（429），请稍后再试。"
    return f"水鱼查分器返回异常状态码 {status}，请稍后再试。"


def _normalize_df_mai_chart(c: dict[str, Any]) -> dict[str, Any]:
    raw_type = str(c.get("type") or "").strip().lower()
    ctype = "dx" if raw_type == "dx" else "standard"
    return {
        "song_id": c.get("song_id"),
        "song_name": str(c.get("title") or c.get("song_name") or ""),
        "type": ctype,
        "level_index": c.get("level_index"),
        "ds": c.get("ds"),
        "level": str(c.get("level") or ""),
        "achievements": c.get("achievements"),
        "dx_rating": c.get("ra") if c.get("ra") is not None else c.get("dx_rating"),
        "fc": str(c.get("fc") or ""),
        "fs": str(c.get("fs") or ""),
    }


def _normalize_df_chu_chart(c: dict[str, Any]) -> dict[str, Any]:
    sid = c.get("mid")
    if sid is None:
        sid = c.get("id") if c.get("id") is not None else c.get("song_id")
    ra = c.get("ra") if c.get("ra") is not None else c.get("rating")
    fc = c.get("fc") if c.get("fc") is not None else c.get("full_combo", "")
    artist = c.get("artist") if c.get("artist") not in (None, "") else c.get("artistName", "")
    return {
        "id": sid,
        "song_name": str(c.get("title") or c.get("song_name") or ""),
        "artist": str(artist or ""),
        "level_index": c.get("level_index"),
        "ds": c.get("ds"),
        "level": str(c.get("level") or ""),
        "score": c.get("score"),
        "rating": ra,
        "full_combo": str(fc or ""),
    }


def _normalize_df_maimai(payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """将水鱼舞萌玩家查询响应标准化为与落雪兼容的 (player, bests)。"""
    player = {
        "name": str(payload.get("nickname") or payload.get("username") or "未知玩家"),
        "rating": int(payload.get("rating") or 0),
    }
    charts = payload.get("charts") if isinstance(payload.get("charts"), dict) else {}
    # 水鱼中 sd 为旧曲 B35、dx 为新曲 B15
    sd_raw = charts.get("sd") if isinstance(charts.get("sd"), list) else []
    dx_raw = charts.get("dx") if isinstance(charts.get("dx"), list) else []
    bests = {
        "standard": [_normalize_df_mai_chart(c) for c in sd_raw if isinstance(c, dict)],
        "dx": [_normalize_df_mai_chart(c) for c in dx_raw if isinstance(c, dict)],
    }
    return player, bests


def _normalize_df_chunithm(payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """将水鱼中二玩家查询响应标准化为与落雪兼容的 (player, bests)，绝不把 r10 混作 n20。"""
    try:
        rating = float(payload.get("rating") or 0.0)
    except (TypeError, ValueError):
        rating = 0.0
    player = {
        "name": str(payload.get("nickname") or payload.get("username") or "未知玩家"),
        "rating": rating,
    }
    records = payload.get("records") if isinstance(payload.get("records"), dict) else {}
    b30_raw = records.get("b30") if isinstance(records.get("b30"), list) else []
    n20_raw = records.get("n20") if isinstance(records.get("n20"), list) else []
    bests = {
        "bests": [_normalize_df_chu_chart(c) for c in b30_raw if isinstance(c, dict)],
        "new_bests": [_normalize_df_chu_chart(c) for c in n20_raw if isinstance(c, dict)],
        "selections": [],
    }
    return player, bests


class ChumaiHttpClient:
    """封装公开曲库拉取与落雪玩家成绩查询的 aiohttp 客户端。"""

    def __init__(
        self,
        timeout: int = 15,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._timeout = max(3, int(timeout or 15))
        self._session = session
        self._owns_session = session is None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self._timeout),
                headers=DEFAULT_HEADERS,
            )
            self._owns_session = True
        return self._session

    async def close(self) -> None:
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def fetch_json(self, url: str) -> Any:
        session = await self._get_session()
        async with session.get(url, headers=DEFAULT_HEADERS) as resp:
            if resp.status >= 400:
                raise LxnsApiError(resp.status, f"请求 {url} 失败：HTTP {resp.status}")
            return await resp.json(content_type=None)

    async def fetch_iidx_bytes(self, url: str) -> bytes:
        """Download IIDX sources with gzip and retry transient network failures once."""
        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=120, connect=20, sock_read=60)
        headers = {**DEFAULT_HEADERS, "Accept-Encoding": "gzip"}
        for attempt in range(2):
            try:
                async with session.get(url, headers=headers, timeout=timeout, auto_decompress=True) as resp:
                    if resp.status >= 400:
                        raise LxnsApiError(resp.status, f"请求 {url} 失败：HTTP {resp.status}")
                    return await resp.read()
            except (TimeoutError, asyncio.TimeoutError, aiohttp.ClientError):
                if attempt == 1:
                    raise
                await asyncio.sleep(1)

    async def fetch_text(self, url: str) -> str:
        session = await self._get_session()
        async with session.get(url, headers=DEFAULT_HEADERS) as resp:
            if resp.status >= 400:
                raise LxnsApiError(resp.status, f"请求 {url} 失败：HTTP {resp.status}")
            return await resp.text()

    async def _lxns_get(self, path: str, token: str, game_label: str) -> Any:
        clean_token = str(token or "").strip()
        if not clean_token:
            raise LxnsApiError(401, "未配置落雪 Developer Token，无法查询玩家成绩；请在插件配置中填写 developer_token。")
        session = await self._get_session()
        url = f"{LXNS_BASE}{path}"
        headers = {**DEFAULT_HEADERS, "Authorization": clean_token}
        try:
            async with session.get(url, headers=headers) as resp:
                if resp.status >= 400:
                    raise LxnsApiError(resp.status, _map_lxns_status(resp.status, game_label))
                payload = await resp.json(content_type=None)
        except LxnsApiError:
            raise
        except asyncio.TimeoutError as exc:
            raise LxnsApiError(0, f"请求落雪{game_label}接口超时，请稍后再试。") from exc
        except aiohttp.ClientError as exc:
            raise LxnsApiError(0, f"请求落雪{game_label}接口网络异常：{type(exc).__name__}") from exc

        if isinstance(payload, dict) and "data" in payload and payload.get("success", True):
            return payload["data"]
        if isinstance(payload, dict) and payload.get("success") is False:
            code = int(payload.get("code") or 400)
            raise LxnsApiError(code, _map_lxns_status(code, game_label))
        return payload

    async def fetch_maimai_profile(
        self,
        token: str,
        qq: str = "",
        friend_code: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """获取舞萌玩家信息与 B50（先用 qq 或 friend_code 查玩家，再查 bests）。"""
        fc = str(friend_code or "").strip()
        qq_str = str(qq or "").strip()
        if fc:
            player = await self._lxns_get(f"/maimai/player/{urllib.parse.quote(fc, safe='')}", token, "舞萌")
        elif qq_str:
            player = await self._lxns_get(f"/maimai/player/qq/{urllib.parse.quote(qq_str, safe='')}", token, "舞萌")
        else:
            raise LxnsApiError(400, "缺少玩家 QQ 号或好友码。")

        if not isinstance(player, dict):
            raise LxnsApiError(502, "落雪舞萌玩家接口返回数据格式异常（非对象）。")

        if not fc:
            fc = str(player.get("friend_code") or "").strip()
        if not fc:
            raise LxnsApiError(404, "已找到玩家记录，但缺少好友码，无法拉取 B50。")

        bests = await self._lxns_get(f"/maimai/player/{urllib.parse.quote(fc, safe='')}/bests", token, "舞萌")
        if not isinstance(bests, dict):
            raise LxnsApiError(502, "落雪舞萌 B50 接口返回数据格式异常（非对象）。")
        return player, bests

    async def fetch_chunithm_profile(
        self,
        token: str,
        qq: str = "",
        friend_code: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """获取中二节奏玩家信息与 B30+N20。"""
        fc = str(friend_code or "").strip()
        qq_str = str(qq or "").strip()
        if fc:
            player = await self._lxns_get(f"/chunithm/player/{urllib.parse.quote(fc, safe='')}", token, "中二节奏")
        elif qq_str:
            player = await self._lxns_get(f"/chunithm/player/qq/{urllib.parse.quote(qq_str, safe='')}", token, "中二节奏")
        else:
            raise LxnsApiError(400, "缺少玩家 QQ 号或好友码。")

        if not isinstance(player, dict):
            raise LxnsApiError(502, "落雪中二节奏玩家接口返回数据格式异常（非对象）。")

        if not fc:
            fc = str(player.get("friend_code") or "").strip()
        if not fc:
            raise LxnsApiError(404, "已找到玩家记录，但缺少好友码，无法拉取 B50。")

        bests = await self._lxns_get(f"/chunithm/player/{urllib.parse.quote(fc, safe='')}/bests", token, "中二节奏")
        if not isinstance(bests, dict):
            raise LxnsApiError(502, "落雪中二节奏 B50 接口返回数据格式异常（非对象）。")
        return player, bests

    async def _df_post(
        self,
        url: str,
        body: dict[str, Any],
        token: str,
        game_label: str,
    ) -> dict[str, Any]:
        session = await self._get_session()
        headers = dict(DEFAULT_HEADERS)
        clean_token = str(token or "").strip()
        if clean_token:
            headers["Developer-Token"] = clean_token
        try:
            async with session.post(url, json=body, headers=headers) as resp:
                if resp.status >= 400:
                    raise LxnsApiError(resp.status, _map_df_status(resp.status, game_label))
                payload = await resp.json(content_type=None)
        except LxnsApiError:
            raise
        except asyncio.TimeoutError as exc:
            raise LxnsApiError(0, f"请求水鱼{game_label}接口超时，请稍后再试。") from exc
        except aiohttp.ClientError as exc:
            raise LxnsApiError(0, f"请求水鱼{game_label}接口网络异常：{type(exc).__name__}") from exc

        if not isinstance(payload, dict):
            raise LxnsApiError(502, f"水鱼{game_label}接口返回数据格式异常（非对象）。")
        return payload

    async def fetch_df_maimai_profile(
        self,
        qq: str,
        token: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """通过水鱼查分器按 QQ 获取舞萌玩家信息与 B50。"""
        qq_str = str(qq or "").strip()
        if not qq_str:
            raise LxnsApiError(400, "缺少玩家 QQ 号。")
        payload = await self._df_post(
            URLS["df_mai_player"],
            {"qq": qq_str, "b50": True},
            token,
            "舞萌",
        )
        return _normalize_df_maimai(payload)

    async def fetch_df_chunithm_profile(
        self,
        qq: str,
        token: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """通过水鱼查分器按 QQ 获取中二节奏玩家信息与 B30+N20。"""
        qq_str = str(qq or "").strip()
        if not qq_str:
            raise LxnsApiError(400, "缺少玩家 QQ 号。")
        payload = await self._df_post(
            URLS["df_chu_player"],
            {"qq": qq_str},
            token,
            "中二节奏",
        )
        return _normalize_df_chunithm(payload)


def _format_exc_reason(exc: BaseException) -> str:
    if isinstance(exc, LxnsApiError):
        return exc.message
    return f"请求异常（{type(exc).__name__}）"


async def _fetch_dual_source_by_qq(
    client: ChumaiHttpClient,
    is_chu: bool,
    qq_str: str,
    lxns_token: str = "",
    df_token: str = "",
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """按 QQ 并行查询落雪与水鱼，并按总 Rating 自动择优。"""
    has_lxns = bool(str(lxns_token or "").strip())
    tasks: list[Any] = []
    task_names: list[str] = []

    if has_lxns:
        task_names.append("lxns")
        if is_chu:
            tasks.append(client.fetch_chunithm_profile(token=lxns_token, qq=qq_str))
        else:
            tasks.append(client.fetch_maimai_profile(token=lxns_token, qq=qq_str))

    task_names.append("df")
    if is_chu:
        tasks.append(client.fetch_df_chunithm_profile(qq=qq_str, token=df_token))
    else:
        tasks.append(client.fetch_df_maimai_profile(qq=qq_str, token=df_token))

    results = await asyncio.gather(*tasks, return_exceptions=True)
    res_map = dict(zip(task_names, results))

    lxns_res = res_map.get("lxns")
    df_res = res_map.get("df")

    lxns_ok = isinstance(lxns_res, tuple) and len(lxns_res) == 2
    df_ok = isinstance(df_res, tuple) and len(df_res) == 2

    if lxns_ok and df_ok:
        lxns_player, lxns_bests = lxns_res
        df_player, df_bests = df_res
        if is_chu:
            try:
                lxns_r = float(lxns_player.get("rating") or 0.0)
            except (TypeError, ValueError):
                lxns_r = 0.0
            try:
                df_r = float(df_player.get("rating") or 0.0)
            except (TypeError, ValueError):
                df_r = 0.0
            if df_r > lxns_r:
                return df_player, df_bests, f"数据源：水鱼（双源择优：落雪 {lxns_r:.2f} vs 水鱼 {df_r:.2f}）"
            return lxns_player, lxns_bests, f"数据源：落雪（双源择优：落雪 {lxns_r:.2f} vs 水鱼 {df_r:.2f}）"
        else:
            try:
                lxns_r_int = int(float(lxns_player.get("rating") or 0))
            except (TypeError, ValueError):
                lxns_r_int = 0
            try:
                df_r_int = int(float(df_player.get("rating") or 0))
            except (TypeError, ValueError):
                df_r_int = 0
            if df_r_int > lxns_r_int:
                return df_player, df_bests, f"数据源：水鱼（双源择优：落雪 {lxns_r_int} vs 水鱼 {df_r_int}）"
            return lxns_player, lxns_bests, f"数据源：落雪（双源择优：落雪 {lxns_r_int} vs 水鱼 {df_r_int}）"

    if lxns_ok:
        return lxns_res[0], lxns_res[1], "数据源：落雪"
    if df_ok:
        return df_res[0], df_res[1], "数据源：水鱼"

    reasons: list[str] = []
    if has_lxns and isinstance(lxns_res, BaseException):
        reasons.append(f"- 落雪：{_format_exc_reason(lxns_res)}")
    else:
        reasons.append("- 落雪：未配置 developer_token，已跳过")
    if isinstance(df_res, BaseException):
        reasons.append(f"- 水鱼：{_format_exc_reason(df_res)}")

    status_code = 404
    if isinstance(df_res, LxnsApiError) and df_res.status_code:
        status_code = df_res.status_code
    elif isinstance(lxns_res, LxnsApiError) and lxns_res.status_code:
        status_code = lxns_res.status_code
    raise LxnsApiError(status_code, "落雪与水鱼均未成功获取玩家成绩：\n" + "\n".join(reasons))


async def fetch_best_profile(
    client: ChumaiHttpClient,
    game: str = "maimai",
    qq: str = "",
    friend_code: str = "",
    lxns_token: str = "",
    df_token: str = "",
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """双源（落雪 + 水鱼）并行查分并按总 Rating 自动择优。"""
    fc = str(friend_code or "").strip()
    qq_str = str(qq or "").strip()
    is_chu = str(game or "maimai").strip().lower() in ("chunithm", "chu", "chuni", "中二", "中二节奏")

    if fc:
        try:
            if is_chu:
                player, bests = await client.fetch_chunithm_profile(token=lxns_token, qq="", friend_code=fc)
            else:
                player, bests = await client.fetch_maimai_profile(token=lxns_token, qq="", friend_code=fc)
            return player, bests, "数据源：落雪"
        except LxnsApiError as fc_exc:
            if not (_QQ_LIKE_RE.fullmatch(fc) and fc_exc.status_code in (400, 404)):
                raise
            try:
                return await _fetch_dual_source_by_qq(
                    client=client,
                    is_chu=is_chu,
                    qq_str=fc,
                    lxns_token=lxns_token,
                    df_token=df_token,
                )
            except LxnsApiError as qq_exc:
                raise LxnsApiError(
                    qq_exc.status_code or fc_exc.status_code,
                    f"按好友码查询失败（{fc_exc.message}）；已自动按 QQ {fc} 回退双源查询仍失败：\n{qq_exc.message}",
                ) from qq_exc

    if not qq_str:
        raise LxnsApiError(400, "缺少玩家 QQ 号或好友码。")

    return await _fetch_dual_source_by_qq(
        client=client,
        is_chu=is_chu,
        qq_str=qq_str,
        lxns_token=lxns_token,
        df_token=df_token,
    )
