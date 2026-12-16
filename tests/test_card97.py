from __future__ import annotations

import asyncio
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image

from core.board_records import BoardCatalog
from core.cache import ChumaiCache
from core.extra_catalog import EXTRA_GAMES, EXTRA_SOURCES, _wiki_date, build_extra_catalog, valid_extra_source
from core.jackets import (arcade_jacket_path, arcade_jacket_url, clear_hd_miss_cache,
                          ensure_jackets, has_hd_jacket, jacket_url, resolve_jacket_path, sync_all_jackets)
from core.lxns_client import MIRROR_URLS, URLS
from core.parsers import normalize_title, propagate_cross_game_aliases
from core.song_info import _format_bpm, parse_what_song_query, resolve_song_info_cards
from core import song_info_render as render
from extra_fixtures import arcade_song, extra_payloads, iidx_payloads
from test_song_info import _StubEvent, _load_plugin_main


class TestExtraCache(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = ChumaiCache(Path(tmp.name))
        self.payloads = extra_payloads()
        for key in ("arcade_mai", "arcade_chu", "arcade_geki"):
            self.payloads[URLS[key]] = {"songs": []}
        self.payloads[URLS["yuzu_mai_aliases"]] = {"status_code": 200, "content": [{"SongID": 1, "Alias": ["旧外号"]}]}
        self.payloads[URLS["community_chu_aliases"]] = {"songs": [{"cid": "1", "aliases": ["中二外号"]}]}
        self.client = AsyncMock()
        self.client.fetch_iidx_bytes.side_effect = iidx_payloads().__getitem__
        self.client.fetch_json.side_effect = lambda url: self.payloads.get(url, {})
        self.client.fetch_text.return_value = "Title\tSome alias\n"

    async def refresh(self):
        return await self.cache.refresh_all(self.client, enable_jp_diff=False, enable_chunirec_stats=False)

    async def test_four_games_metadata_aliases_and_reload(self):
        summary = await self.refresh()
        self.assertEqual(summary["errors"], {})
        self.assertEqual([summary[f"{g}_songs"] for g in EXTRA_GAMES], [1, 2, 1, 2])
        for game, alias in zip(EXTRA_GAMES, ("黑帝", "伊文斯", "郭沫若", "六天魔王")):
            with self.subTest(game=game):
                self.assertTrue(self.cache.find_song(game, title=alias))
        sv = self.cache.find_song("sdvx", title="黑皇")
        self.assertIn("Kuro Emperor", sv["aliases"])
        self.assertTrue({"Artist", "老婆", "a" * 33}.isdisjoint(sv["aliases"]))
        self.assertEqual(sv["version"], "EXCEED GEAR")
        self.assertEqual(sv["charts"][0]["regions"], {"jp": True})
        self.assertEqual(sv["charts"][0]["level"], "20.9")
        jb = self.cache.find_song("jubeat", title="Evans Community")
        self.assertIn("伊凡斯", jb["aliases"])
        self.assertEqual(jb["version"], "ripples")
        gc = self.cache.find_song("gc", title="郭沫若")
        self.assertEqual((gc["version"], gc["bpm"], gc["release_date"], gc["category"], gc["image_name"]),
                         ("DIAMOND GALAXY", 266, "2020-04-09", "オリジナル", "song.jpg"))
        taiko = self.cache.find_song("taiko", song_id=100)
        self.assertEqual((taiko["version"], taiko["category"], taiko["image_name"]), ("NAC", "ナムコオリジナル", ""))
        self.assertTrue({"六天魔王", "Dairokuten Maou", "Sixth Heaven", "Dai Rokuten", "魔王六"} <= set(taiko["aliases"]))
        self.assertNotIn("儿歌", taiko["aliases"])
        info, = resolve_song_info_cards(self.cache.catalog, "100", game="taiko")
        self.assertEqual(info["bpm"], "250–300")
        self.assertEqual([(c["difficulty_name"], c["level"], c["max_combo"], c["max_density"], c["is_branched"])
                          for c in info["charts"]], [("ONI", "★10", 1200, 7.5, True), ("URA ONI", "★10", 1500, 8, False)])
        self.assertEqual(self.cache.find_song("taiko", 101)["title"], "Wiki Exclusive")
        reloaded = ChumaiCache(self.cache.data_dir)
        counts = reloaded.load_from_disk()
        self.assertEqual([counts[g] for g in EXTRA_GAMES], [1, 2, 1, 2])
        self.assertEqual(reloaded.catalog, self.cache.catalog)

    async def test_optional_degrade_then_mirror_and_reject_200_errors(self):
        saved = {k: self.payloads.pop(URLS[k]) for k in EXTRA_SOURCES}
        cold = await self.refresh()
        self.assertEqual(set(cold["errors"]), set(EXTRA_SOURCES))
        self.assertEqual([cold[f"{g}_songs"] for g in EXTRA_GAMES], [1, 2, 1, 1])
        self.assertEqual(self.cache.find_song("taiko", title="六天魔王")["charts"][0]["level"], "★9")
        self.assertEqual(self.cache.find_song("sdvx", title="黑帝")["version"], "")
        for key, data in saved.items():
            self.payloads[URLS[key]] = {"status_code": 503, "songs": [{"title": "bad"}]}
            if key in MIRROR_URLS:
                cdn, raw = MIRROR_URLS[key]
                self.payloads[cdn] = {"code": 404}
                self.payloads[raw] = data
            else:
                self.payloads[URLS[key]] = data
        self.client.fetch_json.reset_mock()
        self.assertEqual((await self.refresh())["errors"], {})
        calls = [call.args[0] for call in self.client.fetch_json.await_args_list]
        for key in saved.keys() & MIRROR_URLS.keys():
            mirrors = MIRROR_URLS[key]
            self.assertEqual([url for url in calls if url in (URLS[key], *mirrors)], [URLS[key], *mirrors])
            self.payloads[mirrors[-1]] = {"success": False, "message": "HTTP 200 error"}
        self.payloads[URLS["taiko_wiki"]] = [{"title": "bad", "message": "error"}]
        self.payloads[URLS["arcade_sdvx"]] = {"songs": []}
        snapshot = copy.deepcopy(self.cache.catalog)
        warm = await self.refresh()
        self.assertEqual(set(warm["errors"]), {*EXTRA_SOURCES, "arcade_sdvx"})
        self.assertEqual(snapshot, self.cache.catalog)
        self.assertEqual(self.cache._read_json(self.cache._source_file("taiko_wiki")), saved["taiko_wiki"])
        self.assertFalse(list(self.cache.data_dir.rglob("*.tmp")))

    async def test_jubeat_separate_source_rows_and_same_row_types(self):
        await self.refresh()
        for query in ("Evans", "Evans [ 2 ]", "伊文斯"):
            info, = resolve_song_info_cards(self.cache.catalog, query, game="jubeat", strict=True)
            self.assertEqual([(c["type"], c["level"]) for c in info["charts"]], [("std", "10.6"), ("v2", "10.4")])
        payload = self.payloads[URLS["arcade_jubeat"]]
        payload["songs"][0]["sheets"].extend(payload["songs"].pop()["sheets"])
        await self.refresh()
        info, = resolve_song_info_cards(self.cache.catalog, "Evans", game="jubeat")
        self.assertEqual(len(info["charts"]), 2)


class TestExtraAliases(unittest.TestCase):
    def test_curated_asset_per_game(self):
        path = Path(__file__).resolve().parents[1] / "assets" / "otoge_aliases.json"
        table = json.loads(path.read_text(encoding="utf-8"))
        for game in EXTRA_GAMES:
            aliases = table[game]
            self.assertGreaterEqual(len(aliases), 30)
            self.assertEqual(len(aliases), len({normalize_title(t) for t in aliases}))
            self.assertTrue(all(any('\u4e00' <= c <= '\u9fff' for c in ''.join(names)) for names in aliases.values()))

    def test_seven_way_idempotent_and_board_stays_clean(self):
        games = ("maimai", "chunithm", "ongeki", *EXTRA_GAMES)
        catalog = {g: [{"title": "FLOWER", "artist": "TAG", "aliases": [f"外号{i}"], "game": g,
                        "id": i + 1, "charts": [{"difficulty": 3, "type": "dx"}]}] for i, g in enumerate(games)}
        catalog["sdvx"].extend([{"title": "I", "artist": "X", "aliases": ["短名甲"]},
                                {"title": "FLOWER", "artist": "Other", "aliases": ["错曲师"]}])
        catalog["taiko"].append({"title": "I", "artist": "", "aliases": ["空署名"]})
        propagate_cross_game_aliases(catalog)
        for game in games:
            self.assertEqual(set(catalog[game][0]["aliases"]), {f"外号{i}" for i in range(7)})
        self.assertEqual(catalog["sdvx"][1]["aliases"], ["短名甲"])
        self.assertEqual(catalog["taiko"][1]["aliases"], ["空署名"])
        snapshot = copy.deepcopy(catalog)
        propagate_cross_game_aliases(catalog)
        self.assertEqual(snapshot, catalog)
        board = BoardCatalog(catalog, "maimai")
        self.assertNotIn(normalize_title("外号6"), board.by_title)

    def test_tachi_artist_disambiguation_and_ese_reverse_lookup_without_wiki(self):
        arcade = {"songs": [arcade_song("Shared", "novice", 2, artist="X"), arcade_song("Shared", "exhaust", 15, artist="Y")]}
        tachi = [{"title": "Shared", "artist": artist, "data": {"displayVersion": version}, "altTitles": [alias]}
                 for artist, version, alias in (("X", "booth", "艺名甲"), ("Y", "nabla", "艺名乙"))]
        x, y = build_extra_catalog("sdvx", arcade, tachi)
        self.assertEqual((x["version"], x["aliases"]), ("BOOTH", ["艺名甲"]))
        self.assertEqual((y["version"], y["aliases"]), ("∇", ["艺名乙"]))
        taiko, = build_extra_catalog("taiko", {"songs": [arcade_song("百花繚乱", "oni", "★8")]},
                                     ese={"Hyakka Ryouran": {"alias": ["百花繚乱", "社区百花"]}})
        self.assertIn("社区百花", taiko["aliases"])
        self.assertFalse(valid_extra_source("taiko_ese_aliases", {"message": "Unavailable"}))


class TestExtraJackets(unittest.IsolatedAsyncioTestCase):
    async def test_six_cover_sync_default_formats_and_negative_cache(self):
        clear_hd_miss_cache()
        self.addCleanup(clear_hd_miss_cache)
        filenames = {"sdvx": ("v.png", "PNG"), "jubeat": ("j.gif", "GIF"), "gc": ("g.jpg", "JPEG")}
        catalog = {g: [{"id": 1, "image_name": name}, {"id": 2, "image_name": name}]
                   for g, (name, _) in filenames.items()}
        catalog["taiko"] = [{"id": 1, "image_name": "default-cover.png"}]
        catalog["sdvx"].append({"id": 3, "image_name": "absent.png"})
        bodies = {}
        for game, (name, fmt) in filenames.items():
            with Image.new("RGB", (560, 560), (60, 130, 230)) as img:
                stream = io.BytesIO()
                img.save(stream, format=fmt)
            bodies[arcade_jacket_url(game, name)] = stream.getvalue()
        calls = []
        peak = active = 0

        class Response:
            def __init__(self, url):
                self.status = 200 if url in bodies else 404
                self.url = url

            async def __aenter__(self):
                nonlocal peak, active
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0)
                return self

            async def __aexit__(self, *exc):
                nonlocal active
                active -= 1

            async def read(self):
                return bodies[self.url]

        class Session:
            def get(self, url, **kwargs):
                calls.append(url)
                return Response(url)

        session = Session()
        with tempfile.TemporaryDirectory() as tmp:
            stats = await sync_all_jackets(session, tmp, catalog, concurrency=2)
            self.assertEqual(peak, 2)
            self.assertNotIn("taiko", stats)
            self.assertEqual(len(calls), 4)
            self.assertTrue(all("/img/cover/" in url and "cover-m" not in url for url in calls))
            for game, (name, _) in filenames.items():
                self.assertEqual(stats[game]["downloaded"], 1)
                local = arcade_jacket_path(tmp, game, name)
                self.assertEqual(local.read_bytes(), bodies[arcade_jacket_url(game, name)])
                self.assertEqual(resolve_jacket_path(tmp, game, song_id=1, catalog=catalog), local)
                self.assertTrue(has_hd_jacket(tmp, game, name, 1, catalog))
                self.assertEqual((await ensure_jackets(session, tmp, game, [1], catalog=catalog))[1], local)
            self.assertEqual(await ensure_jackets(session, tmp, "taiko", [1], catalog=catalog), {})
            self.assertEqual(arcade_jacket_url("taiko", "default-cover.png"), "")
            self.assertEqual(await sync_all_jackets(session, tmp, catalog, games=("taiko",)), {})
            again = await sync_all_jackets(session, tmp, catalog)
            self.assertEqual(again["sdvx"], {"total": 2, "cached": 1, "downloaded": 0, "failed": 1})
            self.assertEqual(await ensure_jackets(session, tmp, "sdvx", [3], catalog=catalog), {})
            self.assertEqual(len(calls), 4)
            self.assertFalse((Path(tmp) / "jackets" / "taiko").exists())
            self.assertFalse(list(Path(tmp).rglob("*.tmp")))


class TestExtraCardRendering(unittest.TestCase):
    def test_four_hidpi_cards_and_dynamic_columns(self):
        payloads = extra_payloads()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = ChumaiCache(root)
            cache.raw_sources.update({key: payloads[URLS[key]] for key in (*EXTRA_SOURCES, *(f"arcade_{g}" for g in EXTRA_GAMES))})
            cache.rebuild_catalog()
            gif = arcade_jacket_path(root, "jubeat", "evans.gif")
            gif.parent.mkdir(parents=True)
            with Image.new("RGB", (320, 320), (25, 150, 196)) as image:
                image.save(gif, "GIF")
            cards = [resolve_song_info_cards(cache.catalog, title, game=game)[0] for game, title in
                     zip(EXTRA_GAMES, ("黑帝", "伊文斯", "郭沫若", "六天魔王"))]
            self.assertEqual([render._song_info_layout(c)[0] for c in cards], [78] * 4)
            self.assertEqual(render._song_info_layout({**cards[0], "charts": cards[0]["charts"] * 6})[0], 70)
            cases = (("diff", "level", "region"), ("diff", "kind", "level"), ("diff", "level", "version"),
                     ("diff", "level", "combo", "density", "branch"))
            for info, expected in zip(cards, cases):
                game = info["game"]
                with self.subTest(game=game), patch.object(render, "_draw_column_headers", wraps=render._draw_column_headers) as headers, \
                     patch.object(render._Card, "centered_text", autospec=True, side_effect=render._Card.centered_text) as texts:
                    path = render.render_song_info_card(info, root, root, cache.catalog)
                    self.assertTrue(path.name.startswith(game + "_"))
                    self.assertEqual(len(headers.call_args_list), 1)
                    cols = render._draw_column_headers(Mock(), game, render._TABLE_Y, info)
                    self.assertEqual(tuple(cols), expected)
                    strings = [call.args[2] for call in texts.call_args_list]
                    self.assertEqual(strings.count("难度"), 1)
                    with Image.open(path) as image:
                        self.assertEqual((image.format, image.mode, image.width), ("PNG", "RGB", 2880))
                        self.assertEqual(image.height, 2 * render._song_info_layout(info)[-1])
                        self.assertTrue(all(lo < hi for lo, hi in image.getextrema()))
                        if game == "jubeat":
                            self.assertEqual(image.getpixel(((render._COVER_X + 20) * 2, (render._COVER_Y + 20) * 2)), (25, 150, 196))
                            self.assertIn("STD", strings)
                            self.assertIn("[2]", strings)
                        if game == "taiko":
                            self.assertIn("TAIKO", strings)
                            self.assertIn("南梦宫原创", strings)
                            self.assertIn("★ 10 · 10", strings)
                            self.assertIn("7.5/s", strings)
                            self.assertNotIn("NO JACKET", strings)
                            box = (render._COVER_X * 2, render._COVER_Y * 2,
                                   (render._COVER_X + render._COVER_SIZE) * 2, (render._COVER_Y + render._COVER_SIZE) * 2)
                            self.assertTrue(all(lo < hi for lo, hi in image.crop(box).getextrema()))
            self.assertEqual(tuple(render._draw_column_headers(Mock(), "sdvx", 128, {"charts": [{"level": "19.3"}]})), ("diff", "level"))
            self.assertEqual(tuple(render._draw_column_headers(Mock(), "taiko", 128, {"charts": [{"level": "★9"}]})), ("diff", "level"))
            # The same native-size cards are packed into one file, without any intermediates.
            out = root / "composite"
            combined = render.render_song_info_composite(cards, out, root, cache.catalog)
            self.assertEqual(list(out.iterdir()), [combined])
            with Image.open(combined) as image:
                self.assertEqual((image.format, image.mode, image.width), ("PNG", "RGB", 2952))
                self.assertEqual(image.height, sum(2 * render._song_info_layout(c)[-1] for c in cards) + 156)



class TestExtraCommands(unittest.IsolatedAsyncioTestCase):
    def test_all_prefixes(self):
        groups = (("sdvx", "sdvx", "sv", "声音漩涡", "声涡", "Sound Voltex"),
                  ("jubeat", "jubeat", "jb", "乐动魔方", "乐动", "魔方"),
                  ("gc", "gc", "Groove Coaster", "音炫轨道", "音炫", "过山车"),
                  ("taiko", "taiko", "太鼓", "太鼓达人"))
        for game, *prefixes in groups:
            for prefix in prefixes:
                with self.subTest(prefix=prefix):
                    self.assertEqual(parse_what_song_query(f"{prefix}：FLOWER是什么歌"), ("FLOWER", game))
                    self.assertEqual(parse_what_song_query(f"FLOWER是什么歌（{prefix}）"), ("FLOWER", game))
        self.assertEqual(parse_what_song_query("太鼓达人之歌是什么歌"), ("太鼓达人之歌", None))

    async def test_registered_commands_and_seven_game_composite_dispatch(self):
        main = _load_plugin_main()
        with tempfile.TemporaryDirectory() as tmp, patch.object(main.StarTools, "get_data_dir", return_value=tmp), \
             patch.object(main.ChumaiStatsPlugin, "_ensure_bg_task"):
            plugin = main.ChumaiStatsPlugin(context=object(), config={})
            self.addAsyncCleanup(plugin.terminate)
            games = ("maimai", "chunithm", "ongeki", *EXTRA_GAMES)
            for game in games:
                plugin.cache.catalog[game] = [{"game": game, "title": "FLOWER", "aliases": ["TAG花"], "charts": []}]
            with patch.object(plugin, "_send_temp_card", new=AsyncMock()) as send:
                for name, game in zip(("sdvxinfo", "jbinfo", "gcinfo", "taikoinfo"), EXTRA_GAMES):
                    command = getattr(plugin, "cmd_" + name)
                    names = ("sdvxinfo", "svinfo") if game == "sdvx" else (name,)
                    self.assertEqual(command.command_names, names)
                    for route in names:
                        with self.subTest(route=route):
                            event = _StubEvent("user", f"/{route} TAG花")
                            self.assertEqual([r async for r in command(event)], [])
                            send.assert_awaited_once()
                            self.assertIs(send.await_args.args[1], main.render_song_info_card)
                            self.assertEqual(send.await_args.args[2]["game"], game)
                            send.reset_mock()
                for route in plugin.cmd_sdvxinfo.command_names:
                    event = _StubEvent("user", f"/{route}")
                    self.assertEqual([r async for r in plugin.cmd_sdvxinfo(event)],
                                     ["用法：/sdvxinfo <曲名/别名/ID>"])
                send.assert_not_awaited()
                for msg, expected in (("TAG花是什么歌", games), ("sound voltex: TAG花是什么歌", ("sdvx",))):
                    event = _StubEvent("user", msg)
                    event.is_private_chat = lambda: True
                    event.stop_event = Mock()
                    await plugin.on_what_song_query(event)
                    send.assert_awaited_once()
                    event.stop_event.assert_called_once()
                    _, renderer, cards, *_ = send.await_args.args
                    if len(expected) > 1:
                        self.assertIs(renderer, main.render_song_info_composite)
                        self.assertEqual(tuple(c["game"] for c in cards), expected)
                    else:
                        self.assertIs(renderer, main.render_song_info_card)
                        self.assertEqual(cards["game"], expected[0])
                    send.reset_mock()
            with patch.object(plugin.client, "_get_session", new=AsyncMock()) as session:
                await plugin._ensure_song_info_jacket("taiko", {"id": 1, "image_name": "default-cover.png"})
                session.assert_not_awaited()

class TestAudit97(unittest.IsolatedAsyncioTestCase):
    async def test_bad_wiki_date_keeps_memory_and_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = ChumaiCache(Path(tmp))
            payloads = extra_payloads()
            client = AsyncMock()
            client.fetch_iidx_bytes.side_effect = iidx_payloads().__getitem__
            client.fetch_json.side_effect = lambda url: payloads.get(url, {})
            client.fetch_text.return_value = "Song\tAlias\n"
            await cache.refresh_all(client, False, False)
            previous = copy.deepcopy(cache.raw_sources["taiko_wiki"])
            path = cache._source_file("taiko_wiki")
            previous_bytes = path.read_bytes()
            broken = copy.deepcopy(previous)
            broken[-1]["addedDate"] = 10**310
            broken[0]["courses"]["oni"]["maxCombo"] = 1
            payloads[URLS["taiko_wiki"]] = broken
            summary = await cache.refresh_all(client, False, False)
            self.assertIn("taiko_wiki", summary["errors"])
            self.assertEqual(cache.raw_sources["taiko_wiki"], previous)
            self.assertEqual(path.read_bytes(), previous_bytes)
            self.assertEqual(cache.find_song("taiko", 100)["charts"][0]["max_combo"], 1200)
            self.assertEqual(_wiki_date(10**310), "")
            # An already persisted malformed field must also be safe to parse.
            self.assertEqual(build_extra_catalog("taiko", None, broken)[-1]["release_date"], "")

    def test_taiko_real_credit_variants_and_distinct_titles(self):
        rows = [arcade_song("魔宵月", "oni", "★9", artist='あず♪ vs Masahiro "Godspeed" Aoki vs 黒沢ダイスケ'),
                arcade_song("イガク", "oni", "★9", artist="原口 沙輔　ｆｅａｔ． 重音テト"),
                arcade_song("A Long Identical Title", "oni", "★6", artist="Distinct Artist"),
                arcade_song("Unknown Credit", "oni", "★7", artist="")]
        wiki = [{"title": r["title"], "songNo": sid, "artists": artists,
                 "courses": {"oni": {"level": lv, "maxCombo": combo}}}
                for r, (sid, artists, lv, combo) in zip(rows, [
                    ("1531", ['あず♪', 'Masahiro "Godspeed" Aoki', '黒沢ダイスケ'], 10, 639),
                    ("1390", ["原口沙輔", "重音テト"], 10, 631),
                    ("NS2_0017", ["Completely Unrelated"], 10, 1000),
                    ("123", ["Known Artist"], 8, 700),
                ])]
        with tempfile.TemporaryDirectory() as tmp:
            cache = ChumaiCache(Path(tmp))
            cache.raw_sources.update(arcade_taiko={"songs": rows}, taiko_wiki=wiki)
            cache.rebuild_catalog()
            self.assertEqual(len(cache.catalog["taiko"]), 5)
            for sid, combo in ((1531, 639), (1390, 631), (123, 700)):
                info, = resolve_song_info_cards(cache.catalog, str(sid), "taiko", strict=True)
                self.assertEqual(info["charts"][0]["max_combo"], combo)
            self.assertEqual(cache.find_song("taiko", title="A Long Identical Title")["charts"][0]["level"], "★6")
            info, = resolve_song_info_cards(cache.catalog, "ns2_0017", "taiko", strict=True)
            self.assertEqual((info["id"], info["charts"][0]["level"]), ("NS2_0017", "★10"))
            self.assertIsNotNone(cache.find_song("taiko", "NS2_0017"))

    def test_tachi_filters_shared_search_terms_across_collaboration_credits(self):
        for game, diff in (("sdvx", "exhaust"), ("jubeat", "extreme")):
            with self.subTest(game=game):
                tachi = [dict(title="Black Emperor", artist="黒魔", searchTerms=["Chroma", "黒魔", "UniqueOne"]),
                         dict(title="I", artist="黒 魔", searchTerms=["ＣＨＲＯＭＡ", "UniqueTwo"], altTitles=["Actual Title"]),
                         dict(title="ムーニャポヨポヨスッポコニャーゴ", artist="黒魔 vs. かめりあ", searchTerms=["chroma", "Camellia"]),
                         dict(title="Witch in Sweetsland", artist="Team Sweets", searchTerms=["chroma", "camellia"]),
                         dict(title="Black-Emperor", artist="黒魔", searchTerms=["UniqueOne"])]
                arcade = {"songs": [arcade_song(r["title"], diff, "10", artist=r["artist"]) for r in tachi[:4]]}
                songs = build_extra_catalog(game, arcade, tachi[:4])
                self.assertEqual([s["aliases"] for s in songs], [["UniqueOne"], ["Actual Title", "UniqueTwo"], [], []])
                for term in ("chroma", "camellia"):
                    self.assertFalse(resolve_song_info_cards({game: songs}, term, game))
                # A repeated term under alternate spellings of the same title is not global noise.
                first, = build_extra_catalog(game, {"songs": arcade["songs"][:1]}, [tachi[0], {**tachi[-1], "artist": "Other"}])
                self.assertIn("UniqueOne", first["aliases"])

    async def test_bad_wiki_bpm_keeps_cache_and_formats_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = ChumaiCache(Path(tmp))
            payloads = extra_payloads()
            client = AsyncMock()
            client.fetch_iidx_bytes.side_effect = iidx_payloads().__getitem__
            client.fetch_json.side_effect = lambda url: payloads.get(url, {})
            client.fetch_text.return_value = "Song\tAlias\n"
            await cache.refresh_all(client, False, False)
            path = cache._source_file("taiko_wiki")
            previous_bytes = path.read_bytes()
            key = URLS["taiko_wiki"]
            broken = copy.deepcopy(payloads[key])
            broken[0]["bpm"]["max"] = 10**310
            payloads[key] = broken
            self.assertIn("taiko_wiki", (await cache.refresh_all(client, False, False))["errors"])
            self.assertEqual(path.read_bytes(), previous_bytes)
            self.assertEqual(cache.find_song("taiko", 100)["bpm"], {"min": 250, "max": 300})
            self.assertEqual(_format_bpm(broken[0]["bpm"]), "250")
            for invalid in (10**310, float("inf"), float("nan"), -1, 100_001):
                broken[0]["bpm"] = {"min": invalid, "max": 300}
                self.assertFalse(valid_extra_source("taiko_wiki", broken))
            for invalid in (10**310, float("inf"), float("nan"), "-Infinity"):
                self.assertEqual(_format_bpm(invalid), "—")
            self.assertEqual(_format_bpm("180–200"), "180–200")

    def test_wiki_zero_bpm_sentinel_is_valid_and_displays_as_missing(self):
        wiki = [{"songNo": "CS_makaim", "title": "魔界村", "bpm": {"min": 0, "max": 0},
                 "courses": {"oni": {"level": 8}}}]
        self.assertTrue(valid_extra_source("taiko_wiki", wiki))
        songs = build_extra_catalog("taiko", None, wiki)
        self.assertIsNone(songs[0]["bpm"])
        info, = resolve_song_info_cards({"taiko": songs}, "CS_makaim", "taiko")
        self.assertEqual(info["bpm"], "—")
        self.assertEqual(_format_bpm({"min": 0, "max": 180}), "180")

    def test_long_value_fits_with_ascii_ellipsis_and_empty_branch_column_is_hidden(self):
        info = {"game": "gc", "version": "ULTRALONG-VERSION-" * 60, "charts": [{"level": "15"}]}
        card = render._Card(1440, 250, "bg_arcade.png", scale=2)
        try:
            cols = render._draw_column_headers(card, "gc", 128, info)
            col = cols["version"]
            with patch.object(render, "_draw_value") as draw:
                render._draw_extra_value(card, col, 160, 78, info["version"], 27)
            text, size = draw.call_args.args[-2:]
            self.assertEqual(size, 13)
            self.assertTrue(text.endswith("..."))
            self.assertLessEqual(card.text_width(text, size, bold=True, role="display"), col[1] - col[0] - 16)
            taiko = {"charts": [{"level": "★9", "is_branched": False}, {"level": "★10"}]}
            self.assertNotIn("branch", render._draw_column_headers(card, "taiko", 128, taiko))
            taiko["charts"][0]["is_branched"] = True
            self.assertIn("branch", render._draw_column_headers(card, "taiko", 128, taiko))
            for regions in ({"jp": True, "cn": False}, " jp "):
                self.assertEqual(render._extra_values("sdvx", {"regions": regions}, {})["region"], "JP")
        finally:
            card.image.close()

    async def test_corrupt_download_and_transient_hd_errors_are_retryable(self):
        from test_jackets import _FakeSession, _make_png_bytes

        clear_hd_miss_cache()
        self.addCleanup(clear_hd_miss_cache)
        good = _make_png_bytes()
        hd = jacket_url("chunithm", 4010)
        cover = arcade_jacket_url("chunithm", "audit.png")
        songs = {"chunithm": [{"id": 4010, "image_name": "audit.png"}]}
        with tempfile.TemporaryDirectory() as tmp:
            session = _FakeSession({hd: (503, b""), cover: (200, good[:len(good) // 2])})
            self.assertEqual(await ensure_jackets(session, tmp, "chunithm", [4010], catalog=songs), {})
            self.assertFalse(list(Path(tmp).rglob("*.png")))
            session.responses[cover] = (200, good)
            stats = await sync_all_jackets(session, tmp, songs)
            self.assertEqual(stats["chunithm"]["downloaded"], 1)
            session.responses[hd] = (200, good)
            result = await ensure_jackets(session, tmp, "chunithm", [4010], catalog=songs)
            self.assertEqual(result[4010].name, "4010.png")
            result[4010].unlink()
            for status in (404, 410):
                clear_hd_miss_cache()
                session.responses[hd] = (status, b"")
                session.calls.clear()
                await ensure_jackets(session, tmp, "chunithm", [4010], catalog=songs)
                await ensure_jackets(session, tmp, "chunithm", [4010], catalog=songs)
                self.assertEqual(session.calls, [hd])
            self.assertFalse(list(Path(tmp).rglob("*.tmp")))
