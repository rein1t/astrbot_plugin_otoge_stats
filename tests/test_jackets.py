# -*- coding: utf-8 -*-
"""core.jackets 曲绘 ID 映射与 LRU 缓存清理单元测试。"""

from __future__ import annotations

import asyncio
import io
import os
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image

from core.jackets import (
    _is_lowres_webp,
    clear_hd_miss_cache,
    diving_fish_jacket_url,
    has_hd_jacket,
    arcade_jacket_path,
    arcade_jacket_url,
    cleanup_jacket_cache,
    ensure_jackets,
    jacket_cache_path,
    jacket_url,
    normalize_jacket_id,
    resolve_jacket_path,
    sync_all_jackets,
)


class _FakeResp:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self) -> "_FakeResp":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


class _FakeSession:
    def __init__(self, responses: dict[str, tuple[int, bytes]]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def get(self, url: str, timeout=None) -> _FakeResp:
        self.calls.append(url)
        status, body = self.responses.get(url, (404, b""))
        return _FakeResp(status, body)


def _make_png_bytes(color: tuple[int, int, int] = (120, 180, 240)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(buf, format="PNG")
    return buf.getvalue()


class TestJackets(unittest.TestCase):
    def setUp(self):
        clear_hd_miss_cache()
        self.addCleanup(clear_hd_miss_cache)

    def test_normalize_jacket_id_and_url(self) -> None:
        self.assertEqual(normalize_jacket_id("maimai", 11834), 1834)
        self.assertEqual(normalize_jacket_id("maimai", 834), 834)
        self.assertEqual(normalize_jacket_id("maimai", 100001), 100001)
        self.assertEqual(normalize_jacket_id("chunithm", 12345), 12345)
        self.assertIsNone(normalize_jacket_id("maimai", None))
        self.assertIsNone(normalize_jacket_id("maimai", "bad"))
        self.assertEqual(jacket_url("maimai", 1834), "https://assets2.lxns.net/maimai/jacket/1834.png")
        self.assertEqual(jacket_url("chunithm", 12345), "https://assets2.lxns.net/chunithm/jacket/12345.png")

    def test_ensure_jackets_download_hit_and_graceful_skip(self) -> None:
        png_bytes = _make_png_bytes()
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            cached = jacket_cache_path(root, "maimai", 834)
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(png_bytes)
            old_ts = time.time() - 3600
            os.utime(cached, (old_ts, old_ts))

            session = _FakeSession(
                {
                    "https://assets2.lxns.net/maimai/jacket/1234.png": (200, png_bytes),
                    "https://assets2.lxns.net/maimai/jacket/9999.png": (404, b"not found"),
                }
            )
            res = asyncio.run(ensure_jackets(session, root, "maimai", [834, 11234, 9999]))
            self.assertIn(834, res)
            self.assertIn(1234, res)
            self.assertNotIn(9999, res)
            self.assertEqual(len(session.calls), 4)  # 834 命中本地不发请求
            self.assertGreater(cached.stat().st_mtime, old_ts + 100)

    def test_sync_all_is_incremental_concurrent_and_failure_tolerant(self) -> None:
        png = _make_png_bytes()
        base = "https://dp4p6x0xfi5o9.cloudfront.net"
        self.assertEqual(arcade_jacket_url("ongeki", "a b.jpg"), f"{base}/ongeki/img/cover/a%20b.jpg")
        catalog = {"maimai": [{"image_name": "cached.jpg"}, {"image_name": "new.jpg"}],
                   "chunithm": [{"id": 2, "image_name": "chu.jpg"}],
                   "ongeki": [{"image_name": "bad.jpg"}, {"image_name": "bad.jpg"}]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cached = root / "jackets" / "maimai" / "cached.jpg"
            cached.parent.mkdir(parents=True)
            cached.write_bytes(png)
            calls = []
            active = peak = 0

            class Response:
                status = 200

                def __init__(self, url):
                    self.url = url

                async def __aenter__(self):
                    nonlocal active, peak
                    active += 1
                    peak = max(active, peak)
                    await asyncio.sleep(0)
                    return self

                async def __aexit__(self, *exc):
                    nonlocal active
                    active -= 1

                async def read(self):
                    if self.url.endswith("bad.jpg"):
                        raise TimeoutError("offline")
                    return png

            class Session:
                def get(self, url, timeout=None):
                    calls.append(url)
                    return Response(url)

            session = Session()
            stats = asyncio.run(sync_all_jackets(session, root, catalog, concurrency=2))
            self.assertEqual(peak, 2)
            self.assertEqual(stats["maimai"], {"total": 2, "cached": 1, "downloaded": 1, "failed": 0})
            self.assertEqual(stats["chunithm"]["downloaded"], 1)
            self.assertEqual(stats["ongeki"], {"total": 1, "cached": 0, "downloaded": 0, "failed": 1})
            self.assertEqual(len(calls), 3)
            calls.clear()
            asyncio.run(sync_all_jackets(session, root, catalog))
            self.assertEqual(calls, [arcade_jacket_url("ongeki", "bad.jpg")])
            calls.clear()
            legacy = jacket_cache_path(root, "chunithm", 2)
            legacy.write_bytes(png)
            cover = root / "jackets" / "chunithm" / "chu.jpg"
            self.assertEqual(resolve_jacket_path(root, "chunithm", song_id=2, catalog=catalog), legacy)
            self.assertEqual(asyncio.run(ensure_jackets(session, root, "chunithm", [2], catalog=catalog)), {2: legacy, "chu.jpg": legacy})
            self.assertEqual(calls, [])

    def test_upgrade_webp_and_hd_fallback(self):
        png = _make_png_bytes()
        webp = b"RIFF1234WEBP" + b"old data"
        catalog = {"maimai": [{"id": 123, "image_name": "a.jpg"}]}
        df = diving_fish_jacket_url(123)
        lx = jacket_url("maimai", 123)
        url = arcade_jacket_url("maimai", "a.jpg")
        self.assertEqual(df, "https://www.diving-fish.com/covers/00123.png")
        with tempfile.TemporaryDirectory() as tmp:
            cover = arcade_jacket_path(tmp, "maimai", "a.jpg")
            hd = jacket_cache_path(tmp, "maimai", 123)
            cover.parent.mkdir(parents=True)
            cover.write_bytes(webp)
            self.assertTrue(_is_lowres_webp(cover))
            self.assertFalse(_is_lowres_webp(None))
            self.assertFalse(_is_lowres_webp(hd))
            session = _FakeSession({url: (200, png)})
            stats = asyncio.run(sync_all_jackets(session, tmp, catalog))
            self.assertEqual(stats["maimai"]["downloaded"], 1)
            self.assertEqual(cover.read_bytes(), png)
            self.assertFalse(_is_lowres_webp(cover))
            self.assertFalse(has_hd_jacket(tmp, "maimai", "a.jpg", catalog=catalog))
            cover.write_bytes(webp)
            hd.write_bytes(webp)
            session.calls.clear()
            result = asyncio.run(ensure_jackets(session, tmp, "maimai", [123], catalog=catalog, image_names=["a.jpg"]))
            self.assertEqual(session.calls, [df, lx, url])
            self.assertEqual(result, {123: cover, "a.jpg": cover})
            self.assertTrue(has_hd_jacket(tmp, "maimai", "a.jpg", catalog=catalog))
            session.calls.clear()
            asyncio.run(ensure_jackets(session, tmp, "maimai", [], catalog=catalog, image_names=["a.jpg"]))
            self.assertEqual(session.calls, [])
            clear_hd_miss_cache()
            session.responses[lx] = (200, png)
            result = asyncio.run(ensure_jackets(session, tmp, "maimai", [], catalog=catalog, image_names=["a.jpg"]))
            self.assertEqual(session.calls, [df, lx])
            self.assertEqual(result, {123: hd, "a.jpg": hd})
            self.assertEqual(resolve_jacket_path(tmp, "maimai", "a.jpg", catalog=catalog), hd)
            self.assertEqual(resolve_jacket_path(tmp, "maimai", "a.jpg", catalog=catalog, prefer_hd=False), cover)
            self.assertTrue(has_hd_jacket(tmp, "maimai", song_id=123, catalog=catalog))
            hd.unlink()
            session.responses[df] = (200, png)
            session.calls.clear()
            asyncio.run(ensure_jackets(session, tmp, "maimai", [123], catalog=catalog))
            self.assertEqual(session.calls, [df])

    def test_cleanup_jacket_cache_lru_and_expiry(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            mai_dir = root / "jackets" / "maimai"
            chu_dir = root / "jackets" / "chunithm"
            tmp_dir = root / "tmp_cards"
            mai_dir.mkdir(parents=True, exist_ok=True)
            chu_dir.mkdir(parents=True, exist_ok=True)
            tmp_dir.mkdir(parents=True, exist_ok=True)

            now = time.time()
            # 1 个过期文件 (10 天前)
            expired = mai_dir / "1.png"
            expired.write_bytes(b"a" * 100)
            os.utime(expired, (now - 10 * 86400, now - 10 * 86400))

            # 3 个有效文件，按 mtime 从旧到新：2.png < 3.png < 4.png
            for idx, age_sec in ((2, 300), (3, 200), (4, 100)):
                p = chu_dir / f"{idx}.png"
                p.write_bytes(b"b" * 100)
                os.utime(p, (now - age_sec, now - age_sec))

            # 1 个超过 1 小时的临时卡片
            stale_tmp = tmp_dir / "old_card.png"
            stale_tmp.write_bytes(b"c" * 50)
            os.utime(stale_tmp, (now - 4000, now - 4000))

            stats = cleanup_jacket_cache(root, max_files=0, max_bytes=0)
            self.assertEqual(stats["removed_expired"], 0)
            self.assertEqual(stats["removed_lru"], 0)
            self.assertEqual(stats["removed_tmp"], 1)
            self.assertTrue(expired.exists())
            self.assertTrue((chu_dir / "2.png").exists())
            stale_tmp.write_bytes(b"c")
            os.utime(stale_tmp, (now - 4000, now - 4000))
            stats = cleanup_jacket_cache(root, max_files=2, max_bytes=150, max_age_days=7, preserve_jackets=False)
            self.assertEqual(stats["removed_expired"], 1)
            self.assertEqual(stats["removed_lru"], 2)  # 2.png 和 3.png 被淘汰，仅剩 4.png (100B <= 150B)
            self.assertEqual(stats["removed_tmp"], 1)
            self.assertFalse(expired.exists())
            self.assertFalse((chu_dir / "2.png").exists())
            self.assertFalse((chu_dir / "3.png").exists())
            self.assertTrue((chu_dir / "4.png").exists())
            self.assertFalse(stale_tmp.exists())

    def test_rejects_windows_and_traversal_jacket_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for bad in ("D:cover.png", "..\\evil.png", "../evil.png", "sub/cover.png", "bad\x00.png", "..", "."):
                with self.subTest(bad=bad):
                    self.assertIsNone(arcade_jacket_path(root, "maimai", bad))
                    self.assertEqual(arcade_jacket_url("maimai", bad), "")
                    self.assertIsNone(resolve_jacket_path(root, "maimai", image_name=bad))
            valid = arcade_jacket_path(root, "maimai", "cover.png")
            self.assertIsNotNone(valid)
            game_dir = (root / "jackets" / "maimai").resolve()
            self.assertTrue(valid.resolve().is_relative_to(game_dir))


if __name__ == "__main__":
    unittest.main()
