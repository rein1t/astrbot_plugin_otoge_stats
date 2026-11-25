# -*- coding: utf-8 -*-
"""曲绘异步并发拉取与本地 LRU 自动缓存清理模块。"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any, Iterable

import aiohttp


def _norm_game(game: str) -> str:
    g = str(game or "maimai").strip().lower()
    if g in ("chunithm", "chu", "chuni", "中二", "中二节奏"):
        return "chunithm"
    return "maimai"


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


def jacket_url(game: str, jacket_id: int) -> str:
    """构造落雪 CDN 曲绘 URL。"""
    g = _norm_game(game)
    return f"https://assets2.lxns.net/{g}/jacket/{int(jacket_id)}.png"


def jacket_cache_path(cache_dir: str | Path, game: str, jacket_id: int) -> Path:
    """返回曲绘本地落盘路径：data_dir/jackets/{game}/{jacket_id}.png。"""
    return Path(cache_dir) / "jackets" / _norm_game(game) / f"{int(jacket_id)}.png"


def _looks_like_image(data: bytes) -> bool:
    if len(data) < 16:
        return False
    return (
        data.startswith(b"\x89PNG\r\n\x1a\n")
        or data.startswith(b"\xff\xd8\xff")
        or data.startswith(b"RIFF")
        or data.startswith(b"GIF8")
    )


async def ensure_jackets(
    session: aiohttp.ClientSession,
    cache_dir: str | Path,
    game: str,
    song_ids: Iterable[Any],
    timeout: int = 8,
) -> dict[int, Path]:
    """并发拉取缺失曲绘（最多 6 并发），命中本地则刷新访问时间，失败优雅跳过。"""
    g = _norm_game(game)
    root = Path(cache_dir)
    ids: list[int] = []
    seen: set[int] = set()
    for raw_id in song_ids:
        jid = normalize_jacket_id(g, raw_id)
        if jid is not None and jid not in seen:
            seen.add(jid)
            ids.append(jid)

    if not ids:
        return {}

    result: dict[int, Path] = {}
    missing: list[int] = []
    for jid in ids:
        path = jacket_cache_path(root, g, jid)
        try:
            if path.is_file() and path.stat().st_size > 0:
                os.utime(path, None)
                result[jid] = path
                continue
        except OSError:
            pass
        missing.append(jid)

    if not missing or session is None:
        return result

    sem = asyncio.Semaphore(6)
    req_timeout = aiohttp.ClientTimeout(total=max(1, int(timeout or 8)))

    async def _fetch_one(jid: int) -> None:
        url = jacket_url(g, jid)
        dst = jacket_cache_path(root, g, jid)
        async with sem:
            try:
                async with session.get(url, timeout=req_timeout) as resp:
                    if resp.status != 200:
                        return
                    data = await resp.read()
                if not _looks_like_image(data):
                    return
                dst.parent.mkdir(parents=True, exist_ok=True)
                tmp = dst.with_suffix(".png.tmp")
                tmp.write_bytes(data)
                tmp.replace(dst)
                os.utime(dst, None)
                result[jid] = dst
            except Exception:  # noqa: BLE001
                return

    await asyncio.gather(*(_fetch_one(jid) for jid in missing), return_exceptions=True)
    return result


def cleanup_jacket_cache(
    cache_dir: str | Path,
    max_files: int = 200,
    max_bytes: int = 30 * 1024 * 1024,
    max_age_days: int = 7,
) -> dict[str, int]:
    """清理过期与超限曲绘缓存（LRU 按 mtime 从旧到新），顺带清理遗留 tmp_cards。"""
    root = Path(cache_dir)
    jackets_root = root / "jackets"
    now = time.time()
    max_age_sec = max(0, int(max_age_days)) * 86400

    removed_expired = 0
    removed_lru = 0
    removed_tmp = 0

    if jackets_root.exists():
        entries: list[tuple[float, int, Path]] = []
        for path in jackets_root.rglob("*.png"):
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
