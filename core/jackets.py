# -*- coding: utf-8 -*-
"""曲绘模块：arcade-songs cover 全量预下载/增量同步 + 本地缓存兼容维护。"""

from __future__ import annotations

import asyncio
import io
import os
import time
import urllib.parse
from enum import Enum, auto
from pathlib import Path
from typing import Any, Iterable
from uuid import uuid4

import aiohttp
from PIL import Image

from .cache import find_catalog_song
from .extra_catalog import COVER_GAMES, NO_COVER_GAMES, SONG_INFO_EXTRA_GAMES
from .lxns_client import ARCADE_COVER_BASE
from .parsers import normalize_title

# 兼容旧的落雪资源站（仅在后备回退时使用）
LXNS_ASSET_BASE = "https://assets2.lxns.net"

ARCADE_GAMES = ("maimai", "chunithm", "ongeki", *COVER_GAMES)
_COVER_MISS_CACHE: dict[str, float] = {}
_HD_MISS_CACHE: dict[tuple[str, int], float] = {}
_HD_MISS_TTL = 3600


def clear_hd_miss_cache() -> None:
    _HD_MISS_CACHE.clear()
    _COVER_MISS_CACHE.clear()


def _hd_missed(game: str, jid: int) -> bool:
    key = (game, jid)
    expires = _HD_MISS_CACHE.get(key, 0)
    if expires > time.monotonic():
        return True
    _HD_MISS_CACHE.pop(key, None)
    return False


def _norm_game(game: str) -> str:
    g = str(game or "maimai").strip().lower()
    if g in SONG_INFO_EXTRA_GAMES:
        return g
    if g in ("chunithm", "chu", "chuni", "中二", "中二节奏"):
        return "chunithm"
    if g in ("ongeki", "geki", "音击"):
        return "ongeki"
    return "maimai"


def _sanitize_image_name(image_name: Any) -> str:
    """曲绘文件名净化：仅允许纯文件名，拒绝盘符、路径分隔符、.. 与 NUL。"""
    raw = str(image_name or "").strip()
    if not raw or raw in (".", ".."):
        return ""
    if any(bad in raw for bad in (":", "\\", "/", "..", "\x00")):
        return ""
    return raw


def normalize_jacket_id(game: str, song_id: Any) -> int | None:
    """将曲目 ID 规范化为落雪资源站曲绘 ID（舞萌 DX 10000~99999 取模 10000）。"""
    if song_id is None or song_id == "":
        return None
    try:
        sid = int(song_id)
    except (TypeError, ValueError):
        return None
    if sid <= 0:
        return None
    if _norm_game(game) == "maimai" and 10000 <= sid < 100000:
        return sid % 10000
    return sid


def arcade_jacket_url(game: str, image_name: str) -> str:
    """构造 arcade-songs cover 曲绘 URL。"""
    g = _norm_game(game)
    name = _sanitize_image_name(image_name)
    if not name or g in NO_COVER_GAMES:
        return ""
    quoted = urllib.parse.quote(name, safe="")
    return f"{ARCADE_COVER_BASE}/{g}/img/cover/{quoted}"


def arcade_jacket_path(cache_dir: str | Path, game: str, image_name: str) -> Path | None:
    """返回全量曲绘本地落盘路径：data_dir/jackets/{game}/{image_name}。"""
    g = _norm_game(game)
    name = _sanitize_image_name(image_name)
    if not name or g in NO_COVER_GAMES:
        return None
    game_dir = (Path(cache_dir) / "jackets" / g).resolve()
    target = (game_dir / name).resolve()
    if not target.is_relative_to(game_dir) or target == game_dir:
        return None
    return target


def diving_fish_jacket_url(song_id: int) -> str:
    return f"https://www.diving-fish.com/covers/{int(song_id):05d}.png"


def jacket_url(game: str, jacket_id: int) -> str:
    """构造落雪资源站曲绘 URL（兼容旧调用）。"""
    g = _norm_game(game)
    if g in NO_COVER_GAMES:
        return ""
    return f"{LXNS_ASSET_BASE}/{g}/jacket/{int(jacket_id)}.png"


def jacket_cache_path(cache_dir: str | Path, game: str, jacket_id: int) -> Path:
    """返回旧落雪曲绘本地落盘路径：data_dir/jackets/{game}/{jacket_id}.png。"""
    return Path(cache_dir) / "jackets" / _norm_game(game) / f"{int(jacket_id)}.png"


def _looks_like_image(data: bytes) -> bool:
    if len(data) < 16:
        return False
    return (
        data.startswith(b"\x89PNG\r\n\x1a\n")
        or data.startswith(b"\xff\xd8\xff")
        or data.startswith(b"RIFF")
        or data.startswith(b"GIF8")
        or data.startswith(b"WEBP")
    )


def _catalog_songs(catalog: Any, game: str) -> list[dict[str, Any]]:
    if isinstance(catalog, dict):
        songs = catalog.get(game)
        if songs is None:
            songs = catalog.get("indexes", {}).get(game, {}).get("by_id")
        if songs is None:
            songs = [s for s in catalog.values() if isinstance(s, dict)
                     and "image_name" in s and s.get("game", game) == game]
        if isinstance(songs, dict):
            songs = list(songs.values())
    elif isinstance(catalog, list):
        songs = [s for s in catalog if isinstance(s, dict) and s.get("game", game) == game]
    else:
        return []
    return [s for s in songs if isinstance(s, dict)] if isinstance(songs, list) else []


def _cached_nonempty(path: Path | None) -> bool:
    if path is None:
        return False
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _is_lowres_webp(path: Path | None) -> bool:
    if path is None:
        return False
    try:
        with path.open("rb") as stream:
            header = stream.read(12)
        return header.startswith(b"RIFF") and header[8:12] == b"WEBP"
    except OSError:
        return False


def _cached_lossless(path: Path | None) -> bool:
    return _cached_nonempty(path) and not _is_lowres_webp(path)


class _DownloadResult(Enum):
    OK = auto()
    MISSING = auto()
    RETRY = auto()


def _valid_cover_bytes(data: bytes) -> bool:
    if not _looks_like_image(data) or data.startswith((b"RIFF", b"WEBP")):
        return False
    with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "GIF")) as image:
        image.verify()
    # JPEG/GIF verify() can leave pixel data unread; force decoding as well.
    with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "GIF")) as image:
        for frame in range(getattr(image, "n_frames", 1)):
            image.seek(frame)
            image.load()
    return True


async def _download_to(
    session: aiohttp.ClientSession,
    url: str,
    dst: Path,
    sem: asyncio.Semaphore,
    timeout: aiohttp.ClientTimeout,
) -> _DownloadResult:
    """并发下载单张曲绘并原子写盘，失败静默返回 False。"""
    if not url or dst is None:
        return _DownloadResult.RETRY
    async with sem:
        cover = "/img/cover/" in url
        now = time.monotonic()
        if cover and _COVER_MISS_CACHE.get(url, 0) > now:
            return _DownloadResult.RETRY
        if cover:
            _COVER_MISS_CACHE.pop(url, None)
        try:
            async with session.get(url, timeout=timeout) as resp:
                if resp.status != 200:
                    if cover and resp.status in (404, 410):
                        _COVER_MISS_CACHE[url] = time.monotonic() + _HD_MISS_TTL
                    return _DownloadResult.MISSING if resp.status in (404, 410) else _DownloadResult.RETRY
                data = await resp.read()
            if not await asyncio.to_thread(_valid_cover_bytes, data):
                return _DownloadResult.RETRY
            dst.parent.mkdir(parents=True, exist_ok=True)
            # 全量同步与榜单按需下载可能同时写同一张图。
            tmp = dst.with_name(f"{dst.name}.{uuid4().hex}.tmp")
            try:
                tmp.write_bytes(data)
                tmp.replace(dst)
            finally:
                tmp.unlink(missing_ok=True)
            return _DownloadResult.OK
        except Exception:  # noqa: BLE001
            return _DownloadResult.RETRY


async def sync_all_jackets(
    session: aiohttp.ClientSession | None,
    cache_dir: str | Path,
    catalog: Any,
    games: Iterable[str] = ARCADE_GAMES,
    concurrency: int = 12,
    timeout_sec: float = 12.0,
    upgrade_webp: bool = True,
) -> dict[str, dict[str, int]]:
    """从 catalog 收集有封面的游戏全量 image_name：已存在跳过，缺失并发增量下载 cover。

    返回各游戏 ``{total, cached, downloaded, failed}``；单张失败静默计 failed 不中断。
    """
    root = Path(cache_dir)
    stats: dict[str, dict[str, int]] = {}
    pending: list[tuple[str, str, Path]] = []

    for g in dict.fromkeys(map(_norm_game, games)):
        if g not in ARCADE_GAMES:
            continue
        st = stats.setdefault(g, {"total": 0, "cached": 0, "downloaded": 0, "failed": 0})
        seen: set[str] = set()
        for song in _catalog_songs(catalog, g):
            name = _sanitize_image_name(song.get("image_name"))
            if not name or name in seen:
                continue
            seen.add(name)
            st["total"] += 1
            dst = arcade_jacket_path(root, g, name)
            if dst is None:
                continue
            if _cached_nonempty(dst) and (not upgrade_webp or not _is_lowres_webp(dst)):
                st["cached"] += 1
                continue
            pending.append((g, name, dst))

    if not pending or session is None:
        return stats

    sem = asyncio.Semaphore(max(1, int(concurrency or 1)))
    req_timeout = aiohttp.ClientTimeout(total=max(1.0, float(timeout_sec or 12.0)))

    async def _one(game: str, name: str, dst: Path) -> None:
        ok = await _download_to(session, arcade_jacket_url(game, name), dst, sem, req_timeout)
        bucket = stats.setdefault(game, {"total": 0, "cached": 0, "downloaded": 0, "failed": 0})
        if ok is _DownloadResult.OK:
            bucket["downloaded"] += 1
        else:
            bucket["failed"] += 1

    await asyncio.gather(*(_one(g, n, d) for g, n, d in pending), return_exceptions=True)
    return stats


def _find_catalog_song(
    catalog: Any,
    game: str,
    song_id: Any = None,
    title: str = "",
) -> dict[str, Any] | None:
    """在 catalog 中按 song_id 或规范化曲名查曲。"""
    if isinstance(catalog, dict) and "indexes" in catalog:
        song = find_catalog_song(catalog, game, song_id, title)
        if song is not None:
            return song
    songs = _catalog_songs(catalog, game)
    if not songs:
        return None
    if song_id is not None and song_id != "":
        try:
            sid_int = int(song_id)
        except (TypeError, ValueError):
            sid_int = None
        if sid_int is not None:
            for s in songs:
                try:
                    if int(s.get("id")) == sid_int:
                        return s
                except (TypeError, ValueError):
                    continue
    raw_title = str(title or "").strip()
    if raw_title:
        norm = normalize_title(raw_title)
        if norm:
            for s in songs:
                if s.get("norm_title") == norm:
                    return s
            for s in songs:
                if normalize_title(s.get("title")) == norm:
                    return s
    return None


def _find_catalog_song_by_image(catalog: Any, game: str, name: str) -> dict[str, Any] | None:
    return next((s for s in _catalog_songs(catalog, game)
                 if _sanitize_image_name(s.get("image_name")) == name), None) if name else None


def _jacket_identity(game, image_name, song_id, catalog):
    name = _sanitize_image_name(image_name)
    jid = normalize_jacket_id(game, song_id)
    if not name and jid is not None:
        song = _find_catalog_song(catalog, game, song_id=song_id)
        if song is None and jid != song_id:
            song = _find_catalog_song(catalog, game, song_id=jid)
        if song:
            name = _sanitize_image_name(song.get("image_name"))
    if name and jid is None:
        song = _find_catalog_song_by_image(catalog, game, name)
        if song:
            jid = normalize_jacket_id(game, song.get("id"))
    return name, jid


def resolve_jacket_path(
    cache_dir: str | Path,
    game: str,
    image_name: str = "",
    song_id: Any = None,
    catalog: Any = None,
    *, prefer_hd: bool = True,
) -> Path | None:
    """Prefer HD local jackets, falling back to lossless arcade covers."""
    g = _norm_game(game)
    if g in NO_COVER_GAMES:
        return None
    name, jid = _jacket_identity(g, image_name, song_id, catalog)
    cover = arcade_jacket_path(cache_dir, g, name)
    if g in COVER_GAMES:
        return cover if _cached_lossless(cover) else None
    hd = jacket_cache_path(cache_dir, g, jid) if jid is not None else None
    paths = (hd, cover) if prefer_hd and g != "ongeki" else (cover, hd)
    return next((p for p in paths if _cached_lossless(p)), None)


def has_hd_jacket(cache_dir, game, image_name="", song_id=None, catalog=None) -> bool:
    g = _norm_game(game)
    if g in SONG_INFO_EXTRA_GAMES:
        return resolve_jacket_path(cache_dir, g, image_name, song_id, catalog) is not None
    name, jid = _jacket_identity(g, image_name, song_id, catalog)
    hd = jacket_cache_path(cache_dir, g, jid) if jid is not None else None
    if g != "ongeki" and jid is not None:
        if _cached_lossless(hd):
            return True
        if not _hd_missed(g, jid):
            return False
    return _cached_lossless(arcade_jacket_path(cache_dir, g, name) if name else hd)


async def ensure_jackets(
    session: aiohttp.ClientSession,
    cache_dir: str | Path,
    game: str,
    song_ids: Iterable[Any],
    timeout: int = 8,
    catalog: Any = None,
    image_names: Iterable[str] | None = None,
) -> dict[Any, Path]:
    """Fetch HD jackets first, then lossless arcade covers; return both aliases."""
    g = _norm_game(game)
    if g in NO_COVER_GAMES:
        return {}
    result: dict[Any, Path] = {}
    groups: dict[int | None, set[str]] = {}
    for sid in song_ids:
        name, jid = _jacket_identity(g, "", sid, catalog)
        if jid is not None:
            groups.setdefault(jid, set()).add(name)
    for raw_name in image_names or ():
        name, jid = _jacket_identity(g, raw_name, None, catalog)
        if name:
            groups.setdefault(jid, set()).add(name)
    sem = asyncio.Semaphore(6)
    req_timeout = aiohttp.ClientTimeout(total=max(1, int(timeout or 8)))

    async def fetch(url, dst):
        if session is None:
            return _DownloadResult.RETRY
        return await _download_to(session, url, dst, sem, req_timeout)

    def record(key, path):
        result[key] = path
        try:
            os.utime(path, None)
        except OSError:
            pass

    async def one(jid, names):
        names = names - {""}
        hd = jacket_cache_path(cache_dir, g, jid) if jid is not None and g not in COVER_GAMES else None
        if hd is not None and g != "ongeki":
            if not _cached_lossless(hd) and session is not None and not _hd_missed(g, jid):
                urls = [jacket_url(g, jid)]
                if g == "maimai":
                    urls.insert(0, diving_fish_jacket_url(jid))
                permanent = True
                for url in urls:
                    outcome = await fetch(url, hd)
                    if outcome is _DownloadResult.OK:
                        _HD_MISS_CACHE.pop((g, jid), None)
                        break
                    permanent = permanent and outcome is _DownloadResult.MISSING
                else:
                    if permanent:
                        _HD_MISS_CACHE[(g, jid)] = time.monotonic() + _HD_MISS_TTL
            if _cached_lossless(hd):
                record(jid, hd)
                for name in names:
                    record(name, hd)
                return
        for name in sorted(names):
            cover = arcade_jacket_path(cache_dir, g, name)
            if cover is not None and (_cached_lossless(cover) or await fetch(arcade_jacket_url(g, name), cover) is _DownloadResult.OK):
                record(name, cover)
                if jid is not None:
                    record(jid, cover)
            else:
                fallback = resolve_jacket_path(cache_dir, g, name, jid)
                if fallback is not None:
                    record(name, fallback)
                    if jid is not None:
                        record(jid, fallback)
        if not names and hd is not None:
            if _cached_lossless(hd) or (g == "ongeki" and await fetch(jacket_url(g, jid), hd) is _DownloadResult.OK):
                record(jid, hd)

    jobs = [one(jid, names) for jid, names in groups.items() if jid is not None]
    jobs.extend(one(None, {name}) for name in groups.get(None, ()))
    await asyncio.gather(*jobs)
    return result


def cleanup_jacket_cache(
    cache_dir: str | Path,
    max_files: int = 200,
    max_bytes: int = 30 * 1024 * 1024,
    max_age_days: int = 7,
    preserve_jackets: bool = True,
) -> dict[str, int]:
    """清理过期临时卡片图；``preserve_jackets=False`` 时才执行旧 LRU 曲绘清理。

    默认 ``preserve_jackets=True``：全量预下载模式下曲绘属于长期资源，只清理
    ``tmp_cards/*.png`` 过期临时图，绝不误删 ``jackets/`` 全量曲绘。
    """
    root = Path(cache_dir)
    jackets_root = root / "jackets"
    now = time.time()
    max_age_sec = max(0, int(max_age_days)) * 86400

    removed_expired = 0
    removed_lru = 0
    removed_tmp = 0

    if not preserve_jackets and jackets_root.exists():
        entries: list[tuple[float, int, Path]] = []
        for path in jackets_root.rglob("*"):
            if not path.is_file():
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            if max_age_days > 0 and (now - st.st_mtime) > max_age_sec:
                try:
                    path.unlink(missing_ok=True)
                    removed_expired += 1
                except OSError:
                    pass
                continue
            entries.append((st.st_mtime, st.st_size, path))

        entries.sort(key=lambda item: item[0])  # 最旧在前
        total_files = len(entries)
        total_bytes = sum(item[1] for item in entries)

        for _, fsize, path in entries:
            if total_files <= max_files and total_bytes <= max_bytes:
                break
            try:
                path.unlink(missing_ok=True)
                removed_lru += 1
                total_files -= 1
                total_bytes -= fsize
            except OSError:
                continue

    tmp_cards_dir = root / "tmp_cards"
    if tmp_cards_dir.exists():
        for path in tmp_cards_dir.glob("*.png"):
            if not path.is_file():
                continue
            try:
                st = path.stat()
                if (now - st.st_mtime) > 3600:
                    path.unlink(missing_ok=True)
                    removed_tmp += 1
            except OSError:
                continue

    return {
        "removed_expired": removed_expired,
        "removed_lru": removed_lru,
        "removed_tmp": removed_tmp,
    }
