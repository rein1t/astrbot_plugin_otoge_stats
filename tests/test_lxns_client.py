# -*- coding: utf-8 -*-
"""core.lxns_client 与 core.cache 离线单元测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from extra_fixtures import extra_payloads, iidx_payloads

from core.cache import ChumaiCache
from core.lxns_client import ChumaiHttpClient, LxnsApiError, fetch_best_profile


class _FakeResponse:
    def __init__(self, status: int, json_data=None, text_data: str = "") -> None:
        self.status = status
        self._json = json_data
        self._text = text_data

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self, content_type=None):
        return self._json

    async def text(self):
        return self._text


class _FakeSession:
    def __init__(self, routes: dict[str, _FakeResponse]) -> None:
        self._routes = routes
        self.closed = False
        self.seen_headers: list[dict] = []
        self.seen_bodies: list[dict | None] = []

    def get(self, url: str, headers: dict | None = None):
        self.seen_headers.append(headers or {})
        self.seen_bodies.append(None)
        for prefix, resp in self._routes.items():
            if url.endswith(prefix):
                return resp
        return _FakeResponse(404, {"success": False, "code": 404})

    def post(self, url: str, json=None, headers: dict | None = None):
        self.seen_headers.append(headers or {})
        self.seen_bodies.append(json)
        for prefix, resp in self._routes.items():
            if url.endswith(prefix):
                return resp
        return _FakeResponse(404, {"message": "not found"})

    async def close(self):
        self.closed = True


class TestLxnsClientAndCache(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_maimai_profile_by_qq(self) -> None:
        session = _FakeSession(
            {
                "/maimai/player/qq/123456": _FakeResponse(
                    200, {"success": True, "data": {"name": "Alice", "rating": 15000, "friend_code": "998877"}}
                ),
                "/maimai/player/998877/bests": _FakeResponse(
                    200, {"success": True, "data": {"standard": [], "dx": []}}
                ),
            }
        )
        client = ChumaiHttpClient(session=session)
        player, bests = await client.fetch_maimai_profile(token="secret-tok-123", qq="123456")
        self.assertEqual(player["name"], "Alice")
        self.assertEqual(bests["standard"], [])
        self.assertEqual(session.seen_headers[0]["Authorization"], "secret-tok-123")

    async def test_error_codes_and_no_token_leak(self) -> None:
        secret = "my-super-secret-token"
        client_empty = ChumaiHttpClient(session=_FakeSession({}))
        with self.assertRaises(LxnsApiError) as ctx_empty:
            await client_empty.fetch_maimai_profile(token="", qq="123")
        self.assertEqual(ctx_empty.exception.status_code, 401)

        for code, keyword in (
            (401, "Developer Token 无效"),
            (403, "允许第三方获取"),
            (404, "未在落雪咖啡屋查到"),
            (429, "限流"),
        ):
            session = _FakeSession({"/chunithm/player/555": _FakeResponse(code)})
            client = ChumaiHttpClient(session=session)
            with self.assertRaises(LxnsApiError) as ctx:
                await client.fetch_chunithm_profile(token=secret, friend_code="555")
            self.assertEqual(ctx.exception.status_code, code)
            self.assertIn(keyword, ctx.exception.message)
            self.assertNotIn(secret, ctx.exception.message)

        # data: null 防护
        null_session = _FakeSession(
            {"/maimai/player/555": _FakeResponse(200, {"success": True, "data": None})}
        )
        null_client = ChumaiHttpClient(session=null_session)
        with self.assertRaises(LxnsApiError) as ctx_null:
            await null_client.fetch_maimai_profile(token=secret, friend_code="555")
        self.assertEqual(ctx_null.exception.status_code, 502)

    async def test_cache_fault_tolerance_and_disk_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = ChumaiCache(Path(tmp))
            fake_client = AsyncMock(spec=ChumaiHttpClient)
            fake_client.fetch_iidx_bytes.side_effect = iidx_payloads().__getitem__

            extra = extra_payloads(sega_titles={"maimai": "Song One", "chunithm": "Chu One"})

            async def ok_json(url: str):
                if url in extra:
                    return extra[url]
                if url.endswith("/data.json"):
                    return {"versions": [], "songs": []}
                if "maimai/song/list" in url:
                    return {"songs": [{"id": 1, "title": "Song One", "difficulties": {"standard": [], "dx": []}}]}
                if "maimai/alias/list" in url:
                    return {"aliases": []}
                if "yuzuchan.moe" in url:
                    return {"status_code": 200, "content": [{"SongID": 1, "Name": "Song One", "Alias": ["One"]}]}
                if "chunithm/song/list" in url:
                    return {"songs": [{"id": 2, "title": "Chu One", "difficulties": []}]}
                if "chunithm/alias/list" in url:
                    return {"aliases": []}
                if "AmethystTim/chunithm-alias" in url:
                    return {"songs": [{"cid": "2", "aliases": ["Two"]}]}
                if "chart_stats" in url:
                    return {"charts": {}}
                if "music_data" in url:
                    return []
                if "otoge-db.net" in url:
                    return []
                return {}

            fake_client.fetch_json.side_effect = ok_json
            fake_client.fetch_text.side_effect = lambda url: "Song One\tOne\n" if url.endswith(".tsv") else "<table></table>"

            summary1 = await cache.refresh_all(fake_client)
            self.assertEqual(summary1["maimai_songs"], 1)
            self.assertEqual(summary1["chunithm_songs"], 1)
            self.assertEqual(summary1["errors"], {})

            # 模拟部分源失败，旧缓存应保留
            async def partial_fail(url: str):
                if "maimai/song/list" in url:
                    raise RuntimeError("network down")
                return await ok_json(url)

            fake_client.fetch_json.side_effect = partial_fail
            warnings: list[str] = []
            summary2 = await cache.refresh_all(fake_client, warn_fn=warnings.append)
            self.assertIn("lxns_mai_songs", summary2["errors"])
            self.assertEqual(summary2["maimai_songs"], 1)
            self.assertTrue(len(warnings) >= 1)

            # 新建 Cache 实例从磁盘快速加载
            cache2 = ChumaiCache(Path(tmp))
            loaded = cache2.load_from_disk()
            self.assertEqual(loaded["maimai"], 1)
            self.assertEqual(loaded["chunithm"], 1)

    async def test_diving_fish_maimai_and_chunithm_normalization(self) -> None:
        df_secret = "df-secret-token-xyz"
        session = _FakeSession(
            {
                "/api/maimaidxprober/query/player": _FakeResponse(
                    200,
                    {
                        "nickname": "DFPlayer",
                        "rating": 15420,
                        "charts": {
                            "sd": [
                                {
                                    "song_id": 834,
                                    "title": "PANDORA PARADOXXX",
                                    "type": "SD",
                                    "level_index": 3,
                                    "ds": 14.7,
                                    "level": "14+",
                                    "achievements": 100.3210,
                                    "ra": 318,
                                    "fc": "fc",
                                    "fs": "",
                                }
                            ],
                            "dx": [
                                {
                                    "song_id": 11500,
                                    "title": "NewDXSong",
                                    "type": "DX",
                                    "level_index": 3,
                                    "ds": 14.2,
                                    "level": "14",
                                    "achievements": 100.5100,
                                    "ra": 318,
                                    "fc": "ap",
                                    "fs": "fs",
                                }
                            ],
                        },
                    },
                ),
                "/api/chunithmprober/query/player": _FakeResponse(
                    200,
                    {
                        "nickname": "DFChu",
                        "rating": 16.55,
                        "records": {
                            "b30": [
                                {
                                    "mid": 3,
                                    "title": "ChuOld",
                                    "level_index": 3,
                                    "ds": 14.3,
                                    "level": "14",
                                    "score": 1008500,
                                    "ra": 16.40,
                                    "fc": "fullcombo",
                                }
                            ],
                            "n20": [
                                {
                                    "mid": 99,
                                    "title": "ChuNew",
                                    "level_index": 3,
                                    "ds": 14.6,
                                    "level": "14+",
                                    "score": 1009100,
                                    "ra": 16.75,
                                    "fc": "alljustice",
                                }
                            ],
                            "r10": [
                                {
                                    "mid": 777,
                                    "title": "Recent10ShouldNotMix",
                                    "level_index": 3,
                                    "ds": 15.0,
                                    "level": "15",
                                    "score": 1009500,
                                    "ra": 17.15,
                                    "fc": "alljustice",
                                }
                            ],
                        },
                    },
                ),
            }
        )
        client = ChumaiHttpClient(session=session)
        mai_p, mai_b = await client.fetch_df_maimai_profile(qq="123456", token=df_secret)
        self.assertEqual(mai_p["name"], "DFPlayer")
        self.assertEqual(mai_p["rating"], 15420)
        self.assertEqual(mai_b["standard"][0]["type"], "standard")
        self.assertEqual(mai_b["standard"][0]["song_name"], "PANDORA PARADOXXX")
        self.assertEqual(mai_b["dx"][0]["type"], "dx")
        self.assertEqual(session.seen_headers[0]["Developer-Token"], df_secret)
        self.assertEqual(session.seen_bodies[0], {"qq": "123456", "b50": True})

        chu_p, chu_b = await client.fetch_df_chunithm_profile(qq="123456", token="")
        self.assertEqual(chu_p["name"], "DFChu")
        self.assertAlmostEqual(chu_p["rating"], 16.55)
        self.assertEqual(len(chu_b["bests"]), 1)
        self.assertEqual(len(chu_b["new_bests"]), 1)
        self.assertEqual(chu_b["new_bests"][0]["song_name"], "ChuNew")
        self.assertEqual(chu_b["selections"], [])
        self.assertNotIn("Developer-Token", session.seen_headers[1])

        # 水鱼错误不泄露 token
        err_client = ChumaiHttpClient(
            session=_FakeSession({"/api/maimaidxprober/query/player": _FakeResponse(403)})
        )
        with self.assertRaises(LxnsApiError) as ctx:
            await err_client.fetch_df_maimai_profile(qq="123", token=df_secret)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertNotIn(df_secret, ctx.exception.message)

    async def test_fetch_best_profile_dual_source_selection_and_fallback(self) -> None:
        # 1. 水鱼更高 -> 选水鱼
        s_df_win = _FakeSession(
            {
                "/maimai/player/qq/100": _FakeResponse(
                    200, {"success": True, "data": {"name": "LxPlayer", "rating": 15000, "friend_code": "fc1"}}
                ),
                "/maimai/player/fc1/bests": _FakeResponse(200, {"success": True, "data": {"standard": [], "dx": []}}),
                "/api/maimaidxprober/query/player": _FakeResponse(
                    200, {"nickname": "DfPlayer", "rating": 15250, "charts": {"sd": [], "dx": []}}
                ),
            }
        )
        p, _, note = await fetch_best_profile(
            ChumaiHttpClient(session=s_df_win), game="maimai", qq="100", lxns_token="lx", df_token="df"
        )
        self.assertEqual(p["name"], "DfPlayer")
        self.assertIn("数据源：水鱼（双源择优：落雪 15000 vs 水鱼 15250）", note)

        # 2. 落雪更高 -> 选落雪
        s_lx_win = _FakeSession(
            {
                "/maimai/player/qq/100": _FakeResponse(
                    200, {"success": True, "data": {"name": "LxPlayer", "rating": 15300, "friend_code": "fc1"}}
                ),
                "/maimai/player/fc1/bests": _FakeResponse(200, {"success": True, "data": {"standard": [], "dx": []}}),
                "/api/maimaidxprober/query/player": _FakeResponse(
                    200, {"nickname": "DfPlayer", "rating": 15250, "charts": {"sd": [], "dx": []}}
                ),
            }
        )
        p2, _, note2 = await fetch_best_profile(
            ChumaiHttpClient(session=s_lx_win), game="maimai", qq="100", lxns_token="lx", df_token="df"
        )
        self.assertEqual(p2["name"], "LxPlayer")
        self.assertIn("数据源：落雪（双源择优：落雪 15300 vs 水鱼 15250）", note2)

        # 3. 中二双源浮点比较
        s_chu = _FakeSession(
            {
                "/chunithm/player/qq/100": _FakeResponse(
                    200, {"success": True, "data": {"name": "LxChu", "rating": 16.40, "friend_code": "fc2"}}
                ),
                "/chunithm/player/fc2/bests": _FakeResponse(200, {"success": True, "data": {"bests": [], "new_bests": []}}),
                "/api/chunithmprober/query/player": _FakeResponse(
                    200, {"nickname": "DfChu", "rating": 16.55, "records": {"b30": [], "n20": []}}
                ),
            }
        )
        p3, _, note3 = await fetch_best_profile(
            ChumaiHttpClient(session=s_chu), game="chunithm", qq="100", lxns_token="lx"
        )
        self.assertEqual(p3["name"], "DfChu")
        self.assertIn("数据源：水鱼（双源择优：落雪 16.40 vs 水鱼 16.55）", note3)

        # 4. 单边 403/400 自动降级
        s_fallback_df = _FakeSession(
            {
                "/maimai/player/qq/100": _FakeResponse(403),
                "/api/maimaidxprober/query/player": _FakeResponse(
                    200, {"nickname": "DfOnly", "rating": 14800, "charts": {"sd": [], "dx": []}}
                ),
            }
        )
        p4, _, note4 = await fetch_best_profile(
            ChumaiHttpClient(session=s_fallback_df), game="maimai", qq="100", lxns_token="lx"
        )
        self.assertEqual(p4["name"], "DfOnly")
        self.assertEqual(note4, "数据源：水鱼")

        s_fallback_lx = _FakeSession(
            {
                "/maimai/player/qq/100": _FakeResponse(
                    200, {"success": True, "data": {"name": "LxOnly", "rating": 14900, "friend_code": "fc3"}}
                ),
                "/maimai/player/fc3/bests": _FakeResponse(200, {"success": True, "data": {"standard": [], "dx": []}}),
                "/api/maimaidxprober/query/player": _FakeResponse(400),
            }
        )
        p5, _, note5 = await fetch_best_profile(
            ChumaiHttpClient(session=s_fallback_lx), game="maimai", qq="100", lxns_token="lx"
        )
        self.assertEqual(p5["name"], "LxOnly")
        self.assertEqual(note5, "数据源：落雪")

        # 5. 双边均失败汇总原因且不泄露 token
        s_both_fail = _FakeSession(
            {
                "/maimai/player/qq/100": _FakeResponse(403),
                "/api/maimaidxprober/query/player": _FakeResponse(400),
            }
        )
        with self.assertRaises(LxnsApiError) as ctx_both:
            await fetch_best_profile(
                ChumaiHttpClient(session=s_both_fail),
                game="maimai",
                qq="100",
                lxns_token="secret-lx",
                df_token="secret-df",
            )
        self.assertIn("落雪：", ctx_both.exception.message)
        self.assertIn("水鱼：", ctx_both.exception.message)
        self.assertNotIn("secret-lx", ctx_both.exception.message)
        self.assertNotIn("secret-df", ctx_both.exception.message)

    async def test_friend_code_qq_like_fallback_and_400_message(self) -> None:
        # a1) fc 传入 9 位 QQ 号导致落雪好友码接口 400 -> 自动按 qq 回退落雪 /player/qq/ 成功（舞萌）
        s_qq_lx = _FakeSession(
            {
                "/maimai/player/987654321": _FakeResponse(400),
                "/maimai/player/qq/987654321": _FakeResponse(
                    200,
                    {"success": True, "data": {"name": "LxByQQ", "rating": 15100, "friend_code": "111222333444"}},
                ),
                "/maimai/player/111222333444/bests": _FakeResponse(
                    200, {"success": True, "data": {"standard": [], "dx": []}}
                ),
                "/api/maimaidxprober/query/player": _FakeResponse(404),
            }
        )
        p1, _, note1 = await fetch_best_profile(
            ChumaiHttpClient(session=s_qq_lx), game="maimai", friend_code="987654321", lxns_token="lx"
        )
        self.assertEqual(p1["name"], "LxByQQ")
        self.assertEqual(note1, "数据源：落雪")

        # a2) fc 传入 10 位 QQ 号导致落雪好友码接口 400 -> 自动按 qq 回退水鱼成功（中二）
        s_qq_df_chu = _FakeSession(
            {
                "/chunithm/player/1234567890": _FakeResponse(400),
                "/chunithm/player/qq/1234567890": _FakeResponse(404),
                "/api/chunithmprober/query/player": _FakeResponse(
                    200, {"nickname": "DfChuByQQ", "rating": 16.20, "records": {"b30": [], "n20": []}}
                ),
            }
        )
        p2, _, note2 = await fetch_best_profile(
            ChumaiHttpClient(session=s_qq_df_chu), game="chunithm", friend_code="1234567890", lxns_token="lx"
        )
        self.assertEqual(p2["name"], "DfChuByQQ")
        self.assertEqual(note2, "数据源：水鱼")
        self.assertEqual(s_qq_df_chu.seen_bodies[-1], {"qq": "1234567890"})

        # a3) fc 传入 9 位 QQ 号且回退双源也失败 -> 合并报错说明原因
        s_qq_both_fail = _FakeSession(
            {
                "/maimai/player/987654321": _FakeResponse(400),
                "/maimai/player/qq/987654321": _FakeResponse(404),
                "/api/maimaidxprober/query/player": _FakeResponse(404),
            }
        )
        with self.assertRaises(LxnsApiError) as ctx_fb_fail:
            await fetch_best_profile(
                ChumaiHttpClient(session=s_qq_both_fail), game="maimai", friend_code="987654321", lxns_token="lx"
            )
        self.assertIn("按好友码查询失败", ctx_fb_fail.exception.message)
        self.assertIn("已自动按 QQ 987654321 回退双源查询仍失败", ctx_fb_fail.exception.message)

        # b) 非 QQ 格式的非法 fc（含字母 / 超长）返回 400 时不回退，直接输出清晰 400 提示
        for bad_fc in ("abc12345", "1234567890123456"):
            s_bad_fc = _FakeSession(
                {
                    f"/maimai/player/{bad_fc}": _FakeResponse(400),
                    # 即使水鱼有数据也不应回退
                    "/api/maimaidxprober/query/player": _FakeResponse(
                        200, {"nickname": "ShouldNotReach", "rating": 15000, "charts": {"sd": [], "dx": []}}
                    ),
                }
            )
            with self.assertRaises(LxnsApiError) as ctx_bad:
                await fetch_best_profile(
                    ChumaiHttpClient(session=s_bad_fc), game="maimai", friend_code=bad_fc, lxns_token="lx"
                )
            self.assertEqual(ctx_bad.exception.status_code, 400)
            self.assertIn("好友码格式有误或误传入了 QQ 号", ctx_bad.exception.message)
            self.assertIn("friend_code", ctx_bad.exception.message)
            self.assertNotIn("请稍后再试", ctx_bad.exception.message)
            self.assertEqual(s_bad_fc.seen_bodies, [None])


if __name__ == "__main__":
    unittest.main()
