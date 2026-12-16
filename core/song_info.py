# -*- coding: utf-8 -*-
"""八游单曲查歌卡片解析与数据组装模块。"""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

from .extra_catalog import SONG_INFO_EXTRA_GAMES
from .parsers import normalize_title
from .query import _match_song_tier

_GAME_ORDER = ("maimai", "chunithm", "ongeki", *SONG_INFO_EXTRA_GAMES)
_MAX_SONG_ID_DIGITS = 20

_DIFF_NAMES = {
    "maimai": {0: "BASIC", 1: "ADVANCED", 2: "EXPERT", 3: "MASTER", 4: "Re:MASTER"},
    "chunithm": {0: "BASIC", 1: "ADVANCED", 2: "EXPERT", 3: "MASTER", 4: "ULTIMA"},
    "ongeki": {0: "BASIC", 1: "ADVANCED", 2: "EXPERT", 3: "MASTER", 4: "LUNATIC"},
}

_POLITE_PREFIX_RE = re.compile(
    r"^(?:请问一下|请问下|请问|我想问一下|我想问下|想问一下|想问下|问一下|问下|帮我查一下|帮我查下|查一下|查下|帮我问一下|帮我问下)[\s,，:：]*"
)

_TRAILING_PUNCT_RE = re.compile(r"[\s?？!！~～.。]+$")
_WHAT_SONG_RE = re.compile(r"^(.+?)\s*(?:是(?:什么|啥|哪首)歌|是哪首)(?:[啊呀呢吗嘛吧]*)$")

# 泛指词与日常闲聊词停用表（防误触）
_STOPWORDS = frozenset({
    "这",
    "那",
    "它",
    "这个",
    "那个",
    "这首",
    "那首",
    "这首歌",
    "那首歌",
    "这曲",
    "那曲",
    "此曲",
    "bgm",
    "背景音乐",
    "刚才那个",
    "刚刚那个",
    "刚才那首",
    "刚刚那首",
    "她唱的",
    "他唱的",
    "上面那个",
    "下面那个",
    "里面那个",
    "前面那个",
    "后面那个",
    "什么",
    "啥",
    "哪首",
    "哪首歌",
    "什么歌",
    "啥歌",
})

_GAME_TOKEN_MAP = {
    "舞萌": "maimai",
    "舞萌dx": "maimai",
    "maimaidx": "maimai",
    "maimai": "maimai",
    "mai": "maimai",
    "中二": "chunithm",
    "中二节奏": "chunithm",
    "chunithm": "chunithm",
    "chuni": "chunithm",
    "chu": "chunithm",
    "音击": "ongeki",
    "ongeki": "ongeki",
    "geki": "ongeki",
    **{token: game for game, tokens in {
        "sdvx": ("sdvx", "sv", "声音漩涡", "声涡", "soundvoltex"),
        "jubeat": ("jubeat", "jb", "乐动魔方", "乐动", "魔方"),
        "gc": ("gc", "groovecoaster", "音炫轨道", "音炫", "过山车"),
        "taiko": ("taiko", "太鼓达人", "太鼓"),
        "iidx": ("iidx", "二寺", "beatmania", "beatmaniaiidx", "2dx", "bm2dx"),
    }.items() for token in tokens},
}

_GAME_REGEX_PARTS = (r"beatmania\s+iidx", r"sound\s+voltex", r"groove\s+coaster", r"舞萌\s*dx", r"maimai\s*dx")
_GAME_ALT = "|".join((*_GAME_REGEX_PARTS, *sorted(_GAME_TOKEN_MAP, key=len, reverse=True)))
_SUFFIX_GAME_RE = re.compile(
    rf"^(.+?)\s*(?:是(?:什么|啥|哪首)歌|是哪首)(?:[啊呀呢吗嘛吧]*)[?？!！~～.。]*\s*[（(]?\s*({_GAME_ALT})\s*[）)]?$",
    re.IGNORECASE,
)

# 前缀指定游戏：仅当游戏名后紧跟显式分隔符（空白/[:：,，/]/里的/中的/里/的，或「在<游戏>中/里」）时才识别，避免误裁中二中心、舞萌 的士等曲名
_PREFIX_GAME_RE = re.compile(
    rf"^(?P<zai>在\s*)?(?P<game>{_GAME_ALT})(?:(?(zai)(?:里的?|中的?)|(?:里的|中的|里|的))(?:\s*[:：,，/]+)?\s*|\s*[:：,，/]+\s*|\s+)(?P<title>.+)$",
    re.IGNORECASE,
)
# 中缀指定游戏：<title>在<game> / <title>里的<game> / <title>(<game>)
_INFIX_GAME_RE = re.compile(
    rf"^(?P<title>.+?)\s*(?:在\s*(?P<game1>{_GAME_ALT})|[（(]\s*(?P<game2>{_GAME_ALT})\s*[）)])$",
    re.IGNORECASE,
)

_LUN_PREFIX_RE = re.compile(r"^\s*(?:\(lun\)|\[lun\]|【lun】)\s*", re.IGNORECASE)


def _strip_outer_quotes(text: str) -> str:
    s = text.strip()
    pairs = (("《", "》"), ("「", "」"), ("『", "』"), ('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’"))
    changed = True
    while changed and len(s) >= 2:
        changed = False
        for left, right in pairs:
            if s.startswith(left) and s.endswith(right):
                s = s[len(left) : -len(right)].strip()
                changed = True
                break
    return s


def _map_game_token(token: str) -> str | None:
    key = re.sub(r"\s+", "", str(token or "").strip().lower())
    return _GAME_TOKEN_MAP.get(key)


def parse_what_song_query(text: str) -> tuple[str, str | None] | None:
    """解析自然语言「XX是什么歌」，返回 ``(曲名, 指定游戏或None)``；非查歌问句或泛指停用词返回 ``None``。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    raw = _TRAILING_PUNCT_RE.sub("", raw).strip()
    raw = _POLITE_PREFIX_RE.sub("", raw).strip()
    if not raw:
        return None

    game: str | None = None
    body: str | None = None

    m_suf = _SUFFIX_GAME_RE.match(raw)
    if m_suf:
        body = m_suf.group(1).strip()
        game = _map_game_token(m_suf.group(2))
    else:
        m_what = _WHAT_SONG_RE.match(raw)
        if not m_what:
            return None
        body = m_what.group(1).strip()

    if not body:
        return None

    if game is None:
        m_in = _INFIX_GAME_RE.match(body)
        if m_in:
            g_tok = m_in.group("game1") or m_in.group("game2") or ""
            mapped = _map_game_token(g_tok)
            if mapped:
                game = mapped
                body = m_in.group("title").strip()

    if game is None:
        m_pre = _PREFIX_GAME_RE.match(body)
        if m_pre:
            mapped = _map_game_token(m_pre.group("game"))
            if mapped:
                game = mapped
                body = m_pre.group("title").strip()

    body = _strip_outer_quotes(body)
    body = re.sub(r"\s+", " ", body).strip()
    if not body:
        return None

    if body.lower() in _STOPWORDS:
        return None

    return body, game


def _format_bpm(bpm: Any) -> str:
    if isinstance(bpm, dict):
        lo, hi = (_format_bpm(bpm.get(k)) for k in ("min", "max"))
        if lo == hi or hi == "—":
            return lo
        return hi if lo == "—" else f"{lo}–{hi}"
    if bpm is None or bpm == "":
        return "—"
    try:
        val = float(bpm)
    except OverflowError:
        return "—"
    except (TypeError, ValueError):
        # Preserve textual ranges supplied by the original arcade sources.
        return bpm.strip() or "—" if isinstance(bpm, str) else "—"
    if not math.isfinite(val) or val <= 0:
        return "—"
    if val.is_integer():
        return str(int(val))
    return f"{val:.2f}".rstrip("0").rstrip(".")


def _format_release_date(val: Any) -> str:
    s = str(val or "").strip()
    if not s:
        return "—"
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    return s


def _strip_lun_prefix(title: str) -> str:
    return _LUN_PREFIX_RE.sub("", str(title or "")).strip()


def _is_lunatic_song_entry(song: dict[str, Any]) -> bool:
    title = str(song.get("title") or "")
    if _LUN_PREFIX_RE.match(title):
        return True
    charts = song.get("charts") or []
    return bool(charts) and all(c.get("difficulty") == 4 or c.get("is_lunatic") for c in charts)


def _norm_artist(val: Any) -> str:
    s = unicodedata.normalize("NFKC", str(val or ""))
    return re.sub(r"\s+", " ", s).strip().casefold()


def _merge_ongeki_lunatic(song: dict[str, Any], pool: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """合并音击普通谱面与独立的 ``(LUN) ...`` 条目。"""
    base_norm = normalize_title(_strip_lun_prefix(str(song.get("title") or "")))
    na = _norm_artist(song.get("artist"))
    is_lun_entry = _is_lunatic_song_entry(song)

    primary = song
    paired: dict[str, Any] | None = None
    exact_candidates: list[tuple[dict[str, Any], bool]] = []
    fallback_candidates: list[tuple[dict[str, Any], bool]] = []

    for cand in pool:
        if cand is song:
            continue
        cand_base = normalize_title(_strip_lun_prefix(str(cand.get("title") or "")))
        if not cand_base or cand_base != base_norm:
            continue
        cand_is_lun = _is_lunatic_song_entry(cand)
        if cand_is_lun == is_lun_entry:
            continue
        nb = _norm_artist(cand.get("artist"))
        if na and nb:
            if na == nb:
                exact_candidates.append((cand, cand_is_lun))
        else:
            fallback_candidates.append((cand, cand_is_lun))

    chosen = exact_candidates[0] if exact_candidates else (fallback_candidates[0] if fallback_candidates else None)
    if chosen is not None:
        cand, cand_is_lun = chosen
        if is_lun_entry and not cand_is_lun:
            primary = cand
            paired = song
        else:
            paired = cand

    merged_charts: list[dict[str, Any]] = []
    seen_keys: set[tuple[int, bool]] = set()
    for src in (primary, paired):
        if src is None:
            continue
        for c in src.get("charts") or []:
            diff = int(c.get("difficulty") if c.get("difficulty") is not None else 0)
            is_lun = bool(c.get("is_lunatic") or diff == 4)
            key = (diff, is_lun)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            merged_charts.append(c)

    return primary, merged_charts


_JUBEAT_V2_RE = re.compile(r"\s*\[\s*2\s*\]\s*$")


def _jubeat_charts(song, pool):
    """The live arcade feed puts [2] in separate rows, with separate cover IDs."""
    charts = list(song.get("charts") or [])
    kinds = {ch["type"] for ch in charts}
    if len(kinds) != 1 or not kinds <= {"std", "v2"}:
        return charts
    other = "v2" if "std" in kinds else "std"
    title = normalize_title(_JUBEAT_V2_RE.sub("", song["title"]))
    artist = _norm_artist(song.get("artist"))
    matches = []
    for candidate in pool:
        if candidate is song or normalize_title(_JUBEAT_V2_RE.sub("", candidate["title"])) != title:
            continue
        credit = _norm_artist(candidate.get("artist"))
        if (credit and artist and credit != artist) or (len(title) <= 3 and credit != artist):
            continue
        matching = [ch for ch in candidate.get("charts", ()) if ch["type"] == other]
        if matching:
            matches.append(matching)
    return charts + matches[0] if len(matches) == 1 else charts


def _normalize_chart(game: str, c: dict[str, Any]) -> dict[str, Any]:
    diff_idx = int(c.get("difficulty") if c.get("difficulty") is not None else 0)
    is_lunatic = bool(c.get("is_lunatic") or (game == "ongeki" and diff_idx == 4))
    diff_names = _DIFF_NAMES.get(game, _DIFF_NAMES["maimai"])
    diff_name = diff_names.get(diff_idx) or str(c.get("difficulty_name") or diff_idx)
    if is_lunatic and game == "ongeki":
        diff_name = "LUNATIC"

    cn_const = c.get("level_value")
    jp_const = c.get("jp_constant")
    notes_raw = c.get("notes")
    notes = dict(notes_raw) if isinstance(notes_raw, dict) else {}
    if notes.get("total") is None and c.get("combo") is not None:
        notes["total"] = c.get("combo")

    bells = c.get("bells")
    if bells is None and notes.get("bell") is not None:
        bells = notes.get("bell")

    designer = str(c.get("note_designer") or "").strip()
    if designer == "-":
        designer = ""

    chunirec = dict(c["chunirec"]) if isinstance(c.get("chunirec"), dict) else None

    return {
        "type": str(c.get("type") or ""),
        "difficulty": diff_idx,
        "difficulty_name": diff_name,
        "level": str(c.get("level") or ""),
        "cn_const": float(cn_const) if cn_const is not None else None,
        "jp_const": float(jp_const) if jp_const is not None else None,
        "note_designer": designer,
        "notes": notes,
        "bells": bells,
        "is_lunatic": is_lunatic,
        "chunirec": chunirec,
    }


def _build_song_info_dict(game: str, song: dict[str, Any], pool: list[dict[str, Any]]) -> dict[str, Any]:
    if game == "ongeki":
        primary, raw_charts = _merge_ongeki_lunatic(song, pool)
    else:
        primary = song
        raw_charts = _jubeat_charts(song, pool) if game == "jubeat" else list(song.get("charts") or [])

    charts = [dict(c) for c in raw_charts] if game in SONG_INFO_EXTRA_GAMES else [_normalize_chart(game, c) for c in raw_charts]
    if game == "maimai":
        deduped: dict[tuple[str, int], dict[str, Any]] = {}

        def _completeness(ch: dict[str, Any]) -> int:
            score = 0
            if ch.get("cn_const") is not None:
                score += 2
            if ch.get("jp_const") is not None:
                score += 2
            if ch.get("note_designer"):
                score += 1
            notes = ch.get("notes") or {}
            if notes.get("total") is not None:
                score += 2
            score += sum(1 for k in ("tap", "hold", "slide", "touch", "break") if notes.get(k) is not None)
            return score

        for ch in charts:
            key = (ch["type"], ch["difficulty"])
            prev = deduped.get(key)
            if prev is None or _completeness(ch) > _completeness(prev):
                deduped[key] = ch
        charts = list(deduped.values())
        charts.sort(key=lambda ch: (0 if ch["type"] == "standard" else 1, ch["difficulty"]))
    elif game == "jubeat":
        charts.sort(key=lambda ch: (ch["type"] != "std", ch["difficulty"]))
    else:
        charts.sort(key=lambda ch: ch["difficulty"])

    # 去重别名（保持原顺序，过滤与主曲名完全相同的条目）
    title = str(primary.get("title") or "").strip()
    seen_alias: set[str] = {title.lower()} if title else set()
    aliases: list[str] = []
    for raw_a in primary.get("aliases") or []:
        a = str(raw_a or "").strip()
        if not a or a.lower() in seen_alias:
            continue
        seen_alias.add(a.lower())
        aliases.append(a)

    has_sd = game == "maimai" and any(ch["type"] == "standard" for ch in charts)
    has_dx = game == "maimai" and any(ch["type"] == "dx" for ch in charts)
    has_ultima = game == "chunithm" and any(ch["difficulty"] == 4 for ch in charts)
    has_lunatic = game == "ongeki" and any(ch["difficulty"] == 4 or ch["is_lunatic"] for ch in charts)

    return {
        "game": game,
        "id": primary.get("id"),
        "arcade_id": primary.get("arcade_id"),
        "title": title,
        "artist": str(primary.get("artist") or "").strip(),
        "category": str(primary.get("category") or primary.get("genre") or "").strip() or "—",
        "version": str(primary.get("version") or "").strip() or "—",
        "bpm": _format_bpm(primary.get("bpm")),
        "release_date": _format_release_date(primary.get("release_date")),
        "image_name": str(primary.get("image_name") or "").strip(),
        "aliases": aliases,
        "jp_only": bool(primary.get("jp_only")),
        "has_sd": has_sd,
        "has_dx": has_dx,
        "has_ultima": has_ultima,
        "has_lunatic": has_lunatic,
        "charts": charts,
        **({"display_version": primary.get("display_version")} if game == "iidx" else {}),
    }


def _score_song_candidate(song: dict[str, Any], raw_q: str, norm_q: str, q_int: int | None, tier: int) -> tuple[int, int, int, int]:
    sid = song.get("id")
    matched_num_id = q_int is not None and sid is not None and (
        sid == q_int or (song.get("game") == "maimai" and isinstance(sid, int) and sid < 10000 and sid + 10000 == q_int)
    )
    matched_text_id = isinstance(sid, str) and sid.casefold() == raw_q.casefold()
    is_exact_id = 0 if (
        tier == 0 and (matched_num_id or matched_text_id or str(song.get("arcade_id") or "").lower() != str(song.get("title") or "").lower())
    ) else 1
    jp_rank = 1 if song.get("jp_only") else 0
    title_len = len(str(song.get("title") or ""))
    return (is_exact_id, tier, jp_rank, title_len)


def _song_info_tier(song, game, raw_q, norm_q, q_int):
    if game == "iidx" and q_int is not None and q_int in song.get("in_game_ids", ()):
        return 0
    return _match_song_tier(song, raw_q, norm_q, q_int)


def resolve_song_info_cards(
    catalog: dict[str, Any],
    query: str,
    game: str | None = None,
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """检索曲库并按固定八游顺序为每个命中的游戏组装最多 1 张单曲信息卡。"""
    raw_q = str(query or "").strip()
    if not raw_q or not isinstance(catalog, dict):
        return []

    target_games = (game,) if game in _GAME_ORDER else _GAME_ORDER
    norm_q = normalize_title(raw_q)
    # 只将合理长度的纯 ASCII 数字视为曲目 ID，超长数字仍可作为曲名检索。
    q_int = int(raw_q) if len(raw_q) <= _MAX_SONG_ID_DIGITS and raw_q.isascii() and raw_q.isdigit() else None

    if not strict:
        results: list[dict[str, Any]] = []
        for g in target_games:
            pool = list(catalog.get(g) or [])
            best: tuple[tuple[int, int, int, int], dict[str, Any]] | None = None
            for song in pool:
                tier = _song_info_tier(song, g, raw_q, norm_q, q_int)
                if tier is None:
                    continue
                score = _score_song_candidate(song, raw_q, norm_q, q_int, tier)
                if best is None or score < best[0]:
                    best = (score, song)
            if best is not None:
                results.append(_build_song_info_dict(g, best[1], pool))
        return results

    # strict=True：优先全目标游戏找精确命中（tier 0/1/2）
    exact_hits: dict[str, dict[str, Any]] = {}
    fuzzy_hits: dict[str, dict[str, Any]] = {}
    pools: dict[str, list[dict[str, Any]]] = {}

    for g in target_games:
        pool = list(catalog.get(g) or [])
        pools[g] = pool
        best_exact: tuple[tuple[int, int, int, int], dict[str, Any]] | None = None
        best_fuzzy: tuple[tuple[int, int, int, int], dict[str, Any]] | None = None
        for song in pool:
            tier = _song_info_tier(song, g, raw_q, norm_q, q_int)
            if tier is None:
                continue
            score = _score_song_candidate(song, raw_q, norm_q, q_int, tier)
            if tier <= 2:
                if best_exact is None or score < best_exact[0]:
                    best_exact = (score, song)
            elif tier == 3 and len(norm_q) >= 4:
                if best_fuzzy is None or score < best_fuzzy[0]:
                    best_fuzzy = (score, song)
        if best_exact is not None:
            exact_hits[g] = best_exact[1]
        elif best_fuzzy is not None:
            fuzzy_hits[g] = best_fuzzy[1]

    chosen = exact_hits if exact_hits else fuzzy_hits
    return [_build_song_info_dict(g, chosen[g], pools[g]) for g in target_games if g in chosen]
