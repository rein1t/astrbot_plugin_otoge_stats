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
    cleanup_jacket_cache,
    ensure_jackets,
    jacket_cache_path,
    jacket_url,
    normalize_jacket_id,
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
            self.assertEqual(len(session.calls), 2)  # 834 命中本地不发请求
            self.assertGreater(cached.stat().st_mtime, old_ts + 100)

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

            stats = cleanup_jacket_cache(root, max_files=2, max_bytes=150, max_age_days=7)
            self.assertEqual(stats["removed_expired"], 1)
            self.assertEqual(stats["removed_lru"], 2)  # 2.png 和 3.png 被淘汰，仅剩 4.png (100B <= 150B)
            self.assertEqual(stats["removed_tmp"], 1)
            self.assertFalse(expired.exists())
            self.assertFalse((chu_dir / "2.png").exists())
            self.assertFalse((chu_dir / "3.png").exists())
            self.assertTrue((chu_dir / "4.png").exists())
            self.assertFalse(stale_tmp.exists())


if __name__ == "__main__":
    unittest.main()
