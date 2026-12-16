"""Phase 1：Pillow 真出图，AstrBot 与网络边界离线 Mock。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from PIL import Image

from core import board_render, render
from core.jackets import arcade_jacket_path, jacket_cache_path
if __package__:
    from .test_main import _StubEvent, _load_plugin_main
else:
    from test_main import _StubEvent, _load_plugin_main

_PNG = b"\x89PNG\r\n\x1a\n"
_ROOT = Path(__file__).resolve().parent
_CARD_ID = "1234567890125678"
_COVER_COLOR = (18, 230, 184)


def _rows(count):
    return [dict(song_id=i + 1, image_name="" if i == 0 else f"cover-{i}.png",
                 title=f"第 {i + 1} 首 · A deliberately long chart title that must fit",
                 difficulty=i % 5, chart_const=14.7, source=("LX", "DF", "RIN")[i % 3])
            for i in range(count)]


def _boards():
    mai = [dict(row, chart_type="dx" if i % 2 else "standard", achievements=100.4567,
                rating=320, fc="ap+" if i % 2 else "fc", fs="fs+") for i, row in enumerate(_rows(50))]
    chu = [dict(row, score=1008765, rating=16.82, full_combo=("1", "alljustice", "3")[i % 3])
           for i, row in enumerate(_rows(30))]
    geki = [dict(row, source="RIN", tech_score=1008765, tech_rating=17.654, rating=17.654,
                 is_lunatic=row["difficulty"] == 4, marks=[("AB+", "AB", "FC")[i % 3], "FB"])
            for i, row in enumerate(_rows(60))]
    p50 = [dict(geki[i], is_lunatic=False, difficulty=i % 4, platinum_stars=i % 5 + 1,
                platinum_score=1024, plat_rating=1.080) for i in range(50)]
    return {
        "maimai": dict(profile={"name": "舞萌玩家"}, source_mode="all", sources=["LX", "DF", "RIN"],
                       source_errors={}, b35=mai[:35], b15=mai[35:], b35_total=11200, b15_total=4800,
                       total_rating=16000),
        "chunithm": dict(profile={"name": "中二玩家"}, source_mode="all", sources=["LX"],
                         source_errors={"DF": "server unavailable"}, b30=chu, b30_avg=16.82, has_n20=False),
        "ongeki": dict(profile={"name": "音击玩家"}, n10=geki[:10], b50=geki[10:], p50=p50,
                       n10_part=3.530, b50_part=17.654, p50_part=1.080, total_rating=22.264),
    }


class TestBoardRendering(unittest.TestCase):
    def _check_png(self, path, size):
        self.assertEqual(path.suffix, ".png")
        self.assertRegex(path.name, r"_\d{18,}_")
        self.assertEqual(path.read_bytes()[:8], _PNG)
        with Image.open(path) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.size, size)
            image.verify()

    def test_full_boards_with_cached_missing_and_corrupt_jackets(self):
        cases = (
            ("maimai", render.render_maimai_b50_card, (3120, 3940),
             ("B35 11200 + B15 4800 = Total 16000", "三服汇总 (LX/DF/RIN)", "35", "15", "100.4567%", "AP+", "FS+")),
            ("chunithm", render.render_chuni_b30_card, (3120, 2764),
             ("B30 均分 16.82  ·  全曲 Top 30（不计新歌榜）", "降级显示：水鱼", "#30 ·", "1,008,765", "14.7 → 16.82", "ULTIMA", "FC", "AJ", "AJC")),
            ("ongeki", render.render_ongeki_b110_card, (2340, 5943),
             ("B50 17.654 + N10 3.530 + P50 1.080 = Total 22.264", "LUNATIC", "#50 ·", "★5 · 1,024", "14.7 → 1.080",
              "14.7 → 17.654", "SSS+", "AB+", "AB", "FC", "FB")),
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache, out = Path(tmp) / "cache", Path(tmp) / "cards"
            boards = _boards()
            for game, renderer, size, expected in cases:
                with self.subTest(game=game):
                    self.assertIs(renderer, getattr(board_render, renderer.__name__))
                    cover = arcade_jacket_path(cache, game, "from-catalog.png")
                    cover.parent.mkdir(parents=True)
                    Image.new("RGB", (90, 110), _COVER_COLOR).save(cover)
                    arcade_jacket_path(cache, game, "cover-2.png").write_bytes(b"bad image")
                    catalog = {game: [{"id": 1, "image_name": cover.name}]}
                    drawn = []
                    original = board_render._Card.text
                    original_centered = board_render._Card.centered_text

                    def track(card, x, y, value, *args, **kwargs):
                        drawn.append(str(value))
                        original(card, x, y, value, *args, **kwargs)

                    def track_centered(card, box, value, *args, **kwargs):
                        drawn.append(str(value))
                        original_centered(card, box, value, *args, **kwargs)

                    with patch.object(board_render._Card, "text", track), \
                            patch.object(board_render._Card, "centered_text", track_centered):
                        path = renderer(boards[game], out, cache, catalog)
                    self.assertEqual(path.parent, out)
                    self._check_png(path, size)
                    for text in expected:
                        self.assertIn(text, "\n".join(drawn))
                    self.assertNotIn("server unavailable", "\n".join(drawn))
                    # 首段：音击的曲序从 N10 开始。首张是实体曲绘，后两张分别缺失、损坏。
                    with Image.open(path) as image:
                        scale = size[0] / 1560
                        y = round(350 * scale)
                        self.assertEqual(image.getpixel((round(80 * scale), y)), _COVER_COLOR)
                        for x in (384, 688):
                            self.assertNotEqual(image.getpixel((round(x * scale), y)), _COVER_COLOR)
                    if game == "chunithm":
                        boards[game].update(source_mode="df", sources=["DF"], source_errors={})
                        self.assertEqual(board_render._source_lines(boards[game], game), ("水鱼", ""))

    def test_chuni_dual_board_full_and_empty_n20_png(self):
        base = _boards()["chunithm"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for count, height, total in ((20, 4300, 16.74), (0, 3220, 10.09)):
                with self.subTest(n20=count):
                    drawn = []
                    original = board_render._Card._draw_text_px

                    def track(card, x, y, value, *args, **kwargs):
                        drawn.append((y, str(value)))
                        original(card, x, y, value, *args, **kwargs)

                    n20 = [dict(row, song_id=i + 31, title=f"New Song {i + 1}")
                           for i, row in enumerate(base["b30"][:count])]
                    n20_avg = 16.62 if count else 0.0
                    data = dict(base, has_n20=True, sources=["RIN"], source_mode="rin", source_errors={},
                                region_label="日服 Mate", n20=n20, n20_avg=n20_avg, total_rating=total)
                    with patch.object(board_render._Card, "_draw_text_px", track):
                        path = render.render_chuni_b30_card(data, root / "cards", root / "cache")
                    self._check_png(path, (3120, height))
                    text = "\n".join(value for _, value in drawn)
                    for expected in (f"RATING {total:.2f}", "BEST 30 + NEW 20", "旧曲榜 16.82",
                                     f"新歌榜 {n20_avg:.2f} · {count}/20", "口径：日服 Mate", "#30 ·"):
                        self.assertIn(expected, text)
                    self.assertEqual("暂无新歌上榜成绩" in text, count == 0)
                    footer_y = next(y for y, value in drawn if value.startswith("Generated by"))
                    last_y = next(y for y, value in drawn if (
                        "New Song 20" in value if count else "暂无新歌上榜成绩" in value))
                    self.assertLess(last_y, footer_y)
                    self.assertLess(footer_y, height - 12)

    def test_source_docs_and_help_use_chinese_board_terms(self):
        removed_term = chr(0x67A0)
        repo = _ROOT.parent
        for path in repo.rglob("*"):
            if (path.is_file() and path.suffix.lower() in {".py", ".md", ".json", ".yaml", ".yml", ".txt"}
                    and ".git" not in path.relative_to(repo).parts):
                self.assertNotIn(removed_term, path.read_text(encoding="utf-8"), str(path.relative_to(repo)))
        help_text = str(board_render._HELP)
        self.assertNotIn(removed_term, help_text)
        for label in ("全曲 Top 30（不计新歌榜）", "旧曲榜（B30）", "新歌榜（N20）"):
            self.assertIn(label, help_text)

    def test_help_png_and_unique_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "nested" / "cards"
            first = render.render_help_card(out)
            second = render.render_help_card(out)
            self.assertNotEqual(first, second)
            self._check_png(first, (3120, 2728))
            self._check_png(second, (3120, 2728))

    def test_chuni_b30_chunirec_rates_propagate_and_render(self):
        from core.board_records import BoardCatalog
        catalog = {
            "chunithm": [{
                "id": 101,
                "title": "Rate Song",
                "artist": "Composer",
                "charts": [{
                    "difficulty": 3,
                    "jp_constant": 14.7,
                    "chunirec": {"sss_pct": 62.34, "sss_plus_pct": 28.91},
                }],
            }],
        }
        row = BoardCatalog(catalog, "chunithm").enrich({
            "song_id": 101, "title": "Rate Song", "difficulty": 3, "score": 1009000, "full_combo": "2",
        })
        self.assertIsNotNone(row)
        self.assertAlmostEqual(row["sss_pct"], 62.34)
        self.assertAlmostEqual(row["sss_plus_pct"], 28.91)
        row["rating"] = 16.85
        row["source"] = "LX"
        drawn = []
        original = board_render._Card.centered_text

        def track(card, box, value, *args, **kwargs):
            drawn.append(board_render._Card._single_line(value))
            original(card, box, value, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            cache, out = Path(tmp) / "cache", Path(tmp) / "cards"
            with patch.object(board_render._Card, "centered_text", track):
                path = render.render_chuni_b30_card(
                    {"profile": {"name": "RateTester"}, "source_mode": "lx", "sources": ["LX"],
                     "source_errors": {}, "b30": [row], "b30_avg": 16.85},
                    out, cache, catalog,
                )
            self._check_png(path, (3120, 964))
            self.assertIn("日服鸟率 62.3% · 鸟加率 28.9%", "\n".join(drawn))

    def test_maimai_marks_normalization(self):
        self.assertEqual(board_render._marks("maimai", {"fc": "fcp", "fs": "fsdp"}), ("FC+", "FDX+"))
        self.assertEqual(board_render._marks("maimai", {"fc": "app", "fs": "fsp"}), ("AP+", "FS+"))
        self.assertEqual(board_render._marks("maimai", {"fc": "fc", "fs": "fsd"}), ("FC", "FDX"))
        self.assertEqual(board_render._marks("maimai", {"fc": "", "fs": "sync"}), ("SYNC",))
        self.assertIn("SYNC", board_render._LAMP_STYLES)

    def test_ongeki_three_badges_with_wide_rating_keeps_all_pills(self):
        card = board_render._Card(400, 200, scale=1.5)
        row = {
            "song_id": 901, "title": "Wide Rating Track", "difficulty": 3,
            "chart_const": 15.5, "tech_score": 1009500, "tech_rating": 18.200, "rating": 18.200,
            "marks": ["AB+", "FB"], "source": "RIN",
        }
        drawn = []
        original = board_render._Card._draw_text_px

        def track(c, x, y, value, *args, **kwargs):
            drawn.append(str(value))
            original(c, x, y, value, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp, patch.object(board_render._Card, "_draw_text_px", track):
            board_render._draw_song_card(card, "ongeki", row, 1, 10, 10, Path(tmp), None, False)
        joined = "\n".join(drawn)
        for token in ("15.5 → 18.200", "AB+", "FB", "RIN"):
            self.assertIn(token, joined)


class _ImageEvent(_StubEvent):
    async def send(self, result):
        path = Path(result[1])
        assert path.read_bytes()[:8] == _PNG, "发送时临时 PNG 必须存在"
        await super().send(result)


class TestPhase1Commands(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.main = _load_plugin_main()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        with patch.object(self.main.StarTools, "get_data_dir", return_value=self.root), patch.object(
            self.main.ChumaiStatsPlugin, "_ensure_bg_task"
        ):
            self.plugin = self.main.ChumaiStatsPlugin(object(), {
                "developer_token": "lx-token", "diving_fish_token": "df-token",
                "rinnet_protocol": "portal", "rinnet_api_base": "https://offline.invalid/", "rinnet_access_token": "global-token",
                "rinnet_refresh_token": "refresh-token", "request_timeout": 23,
            })
        self.addAsyncCleanup(self.plugin.terminate)
        self.session = object()
        self.plugin.client._get_session = AsyncMock(return_value=self.session)
        # 强制隔离网络；RinNET 未绑定分支仍运行真实查询函数来验证提示。
        patcher = patch.object(self.main, "ensure_jackets", new_callable=AsyncMock)
        self.ensure = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch("aiohttp.ClientSession", side_effect=AssertionError("tests must stay offline"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _event(self, user="123456789"):
        return _ImageEvent(user, "")

    async def _invoke(self, command, event, *args):
        return [result async for result in command(event, *args)]

    def _assert_sent_and_removed(self, event):
        self.assertEqual(len(event.sent), 1)
        kind, path = event.sent[0]
        self.assertEqual(kind, "image")
        self.assertEqual(Path(path).parent, self.root / "tmp_cards")
        self.assertFalse(Path(path).exists())

    async def test_rinbind_status_bind_and_validation(self):
        for card_id, expected in (("", "/rinbind <卡号>"), (_CARD_ID, "已绑定 RinNET：1234****5678"),
                                  ("", "当前 RinNET 绑定：1234****5678"), ("123x", "卡号格式无效")):
            event = self._event()
            reply = await self._invoke(self.plugin.cmd_rinbind, event, card_id)
            self.assertEqual(len(reply), 1)
            self.assertIn(expected, reply[0])
            self.assertNotIn(_CARD_ID, reply[0])
            self.assertFalse(event.sent)
        self.assertEqual(self.plugin.binds.get_card_id("123456789"), _CARD_ID)
        self.assertIn("尚未绑定", (await self._invoke(self.plugin.cmd_rinbind, self._event("other")))[0])
        masked = await self._invoke(self.plugin.cmd_rinbind, self._event("other"), "1")
        self.assertEqual(masked, ["已绑定 RinNET：****"])

    async def _check_source_routes(self, game, command, pool):
        self.plugin.binds.bind("123456789", _CARD_ID)
        self.plugin.binds.set_user_tokens("123456789", "personal-token")
        cached = jacket_cache_path(self.root, game, 1)
        cached.parent.mkdir(parents=True)
        Image.new("RGB", (552, 552)).save(cached, format="PNG")
        board = {pool: [dict(row, image_name=name) for row, name in
                        zip(_rows(3), ("cached.png", "missing.png", ""))]}
        cases = (("", "all"), ("lx", "lx"), ("df", "df"), ("rin", "rin"),
                 (" LXNS ", "lx"), ("DIVINGFISH", "df"), ("rinnet", "rin"))
        with patch.object(self.main, f"query_{game}_board", new_callable=AsyncMock, return_value=board) as query:
            for source, mode in cases:
                with self.subTest(game=game, source=source):
                    event = self._event()
                    self.assertEqual(await self._invoke(command, event, source), [])
                    self._assert_sent_and_removed(event)
                    query.assert_awaited_with(source_mode=mode, qq="123456789", lxns_client=self.plugin.client,
                                              rin_card_id=_CARD_ID if mode in ("all", "rin") else "",
                                              rinnet_client=self.plugin.rinnet_client, catalog=self.plugin.cache.catalog,
                                              lxns_token="lx-token", df_token="df-token",
                                              user_rin_token="personal-token" if mode in ("all", "rin") else None)
                    self.ensure.assert_awaited_with(self.session, self.root, game, {2, 3},
                                                    catalog=self.plugin.cache.catalog, image_names={"missing.png"})
            event = self._event()
            label = "mai" if game == "maimai" else "chu"
            self.assertEqual(await self._invoke(command, event, "unknown"), [f"用法：/{label} [lx|df|rin]"])
            self.assertFalse(event.sent)
            self.assertEqual(query.await_count, len(cases))
            self.assertEqual(self.ensure.await_count, len(cases))

    async def test_mai_routes(self):
        await self._check_source_routes("maimai", self.plugin.cmd_mai, "b35")

    async def test_chu_routes(self):
        await self._check_source_routes("chunithm", self.plugin.cmd_chu, "b30")

    async def test_geki_rin_only_and_unbound(self):
        event = self._event()
        self.assertIn("/rinbind <卡号>", (await self._invoke(self.plugin.cmd_geki, event))[0])
        with patch.object(self.main, "query_ongeki_board", new_callable=AsyncMock, return_value={}) as query:
            self.assertIn("仅支持 RinNET", (await self._invoke(self.plugin.cmd_geki, event, "lx"))[0])
            query.assert_not_awaited()
            self.assertFalse(event.sent)
            self.plugin.binds.bind("123456789", _CARD_ID)
            for source in ("", "rin", "RinNET"):
                with self.subTest(source=source):
                    event = self._event()
                    self.assertEqual(await self._invoke(self.plugin.cmd_geki, event, source), [])
                    query.assert_awaited_with(rin_card_id=_CARD_ID, rinnet_client=self.plugin.rinnet_client,
                                              catalog=self.plugin.cache.catalog, user_rin_token=None)
                    self._assert_sent_and_removed(event)

    async def test_help_sends_and_removes_temp_png_for_primary_and_legacy_alias(self):
        handler = self.plugin.cmd_help
        self.assertEqual(handler.command_names, ("音游帮助", "击中萌帮助"))
        routes = {name: handler for name in handler.command_names}
        for command in ("/音游帮助", "/击中萌帮助"):
            with self.subTest(command=command):
                event = self._event()
                event.message_str = command
                self.assertEqual(await self._invoke(routes[command[1:]], event), [])
                self._assert_sent_and_removed(event)

    async def test_help_cleans_up_after_send_failure(self):
        event = self._event()
        event.send = AsyncMock(side_effect=OSError("send failed"))
        self.assertIn("请稍后重试", (await self._invoke(self.plugin.cmd_help, event))[0])
        event.send.assert_awaited_once()
        self.assertFalse(Path(event.send.await_args.args[0][1]).exists())

    async def test_rinnet_config_and_close(self):
        rin = self.plugin.rinnet_client
        self.assertEqual(rin.base_url, "https://offline.invalid")
        self.assertEqual((rin.access_token, rin.refresh_token), ("global-token", "refresh-token"))
        self.assertEqual(rin._timeout.total, 23)
        with patch.object(rin, "close", new_callable=AsyncMock) as close:
            await self.plugin.terminate()
        close.assert_awaited_once()
        self.plugin.config["rinnet_api_base"] = ""
        self.assertIsNone(self.plugin._build_rinnet_client())

    async def test_game_commands_without_password_or_tokens(self):
        for key in ("rinnet_protocol", "rinnet_api_base", "rinnet_access_token", "rinnet_refresh_token"):
            self.plugin.config.pop(key, None)
        self.plugin.config["rinnet_aimedb_port"] = 23345
        rin = self.plugin.rinnet_client = self.plugin._build_rinnet_client()
        self.assertEqual((rin.protocol, rin.base_url, rin.aimedb_port), ("game", "http://aqua.naominet.live", 23345))
        self.assertFalse(rin.username or rin.password or rin.access_token or rin.refresh_token)
        self.assertTrue(rin.has_credentials())
        event = self._event()
        self.assertEqual(await self._invoke(self.plugin.cmd_rinbind, event, "7"), ["已绑定 RinNET：****"])

        async def game_post(path, payload):
            self.assertEqual(str(payload["userId"]), "7")
            if path.endswith("GetUserDataApi"):
                return {"userData": {"userName": "Test player"}}
            if path.endswith("GetUserRatingApi"):
                return {"userRating": {"rating": 0, "ratingList": [], "newRatingList": []}}
            self.assertTrue(path.endswith("GetUserMusicApi"))
            return {"userMusicList": [], "nextIndex": -1}

        with patch.object(rin, "_game_post", side_effect=game_post) as post:
            for command, source in ((self.plugin.cmd_mai, "rin"), (self.plugin.cmd_chu, "rin"),
                                    (self.plugin.cmd_geki, "")):
                event = self._event()
                self.assertEqual(await self._invoke(command, event, source), [])
                self._assert_sent_and_removed(event)
            self.assertEqual(post.await_count, 6)

    def test_chuni_rank_unlinks_partial_on_save_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "cards"
            rank_data = {"constant_label": "14+", "metric": "sss_plus", "metric_label": "鸟加率",
                         "order": "desc", "order_label": "正序", "total_count": 0, "median_rate": 0.0,
                         "top_rate": 0.0, "items": []}
            with patch("core.render.Image.Image.save", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    render.render_chuni_rank_card(rank_data, out_dir, {})
            self.assertEqual(list(out_dir.glob("*.png")), [])
