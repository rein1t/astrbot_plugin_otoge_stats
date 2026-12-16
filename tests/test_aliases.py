# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from extra_fixtures import extra_payloads, iidx_payloads

from core.board_records import BoardCatalog
from core.cache import ChumaiCache
from core.lxns_client import FALLBACK_URLS, URLS
from core.parsers import (
    build_chunithm_catalog,
    build_maimai_catalog,
    build_ongeki_catalog,
    parse_community_chu_aliases,
    parse_gcm_tsv_aliases,
    parse_yuzu_aliases,
    propagate_cross_game_aliases,
    sanitize_and_merge_aliases,
)
from core.query import search_songs


class AliasSystemTests(unittest.IsolatedAsyncioTestCase):
    def test_parse_yuzu_aliases_dict_and_list(self):
        raw_dict = {
            "status_code": 200,
            "content": [
                {"SongID": 8, "Name": "Test Song!", "Alias": ["测试曲", "TS"]},
                {"SongID": "10834", "Name": "PANDORA PARADOXXX", "Alias": ["白潘", "潘朵拉"]},
            ],
        }
        by_id, by_title = parse_yuzu_aliases(raw_dict)
        self.assertEqual(by_id[8], ["测试曲", "TS"])
        self.assertEqual(by_id[10834], ["白潘", "潘朵拉"])
        self.assertEqual(by_title["testsong"], ["测试曲", "TS"])
        self.assertEqual(by_title["pandoraparadoxxx"], ["白潘", "潘朵拉"])

        by_id2, by_title2 = parse_yuzu_aliases(raw_dict["content"])
        self.assertEqual(by_id2, by_id)
        self.assertEqual(by_title2, by_title)

    def test_parse_community_chu_aliases_and_mount_on_lxns_and_otoge(self):
        raw = {
            "songs": [
                {"cid": "1107", "aliases": ["中二老歌"]},
                {"cid": 3030, "aliases": ["日服新曲外号"]},
            ]
        }
        comm_map = parse_community_chu_aliases(raw)
        self.assertEqual(comm_map[1107], ["中二老歌"])
        self.assertEqual(comm_map[3030], ["日服新曲外号"])

        lxns_songs = {"songs": [{"id": 1107, "title": "Old Song", "difficulties": []}]}
        otoge_chu = [{"id": "3030", "title": "Verse New", "lev_mas": "14+", "lev_mas_i": "14.9"}]
        catalog = build_chunithm_catalog(
            lxns_songs, {}, [], otoge_chu, [], community_aliases=comm_map
        )
        by_id = {s["id"]: s for s in catalog}
        self.assertEqual(by_id[1107]["aliases"], ["中二老歌"])
        self.assertEqual(by_id[3030]["aliases"], ["日服新曲外号"])

    def test_parse_gcm_tsv_aliases(self):
        tsv = (
            "PANDORA PARADOXXX\tPando\tWhite Pan\n"
            "\n"
            "ω4\tomega4\tw4\n"
        )
        parsed = parse_gcm_tsv_aliases(tsv)
        self.assertEqual(parsed["pandoraparadoxxx"], ["Pando", "White Pan"])
        self.assertEqual(parsed["ω4"], ["omega4", "w4"])

    def test_sanitize_and_merge_aliases_filters_noise_long_title_and_dedups(self):
        long_str = "复读" * 20
        merged = sanitize_and_merge_aliases(
            "Title",
            (["官方词", "雅迪"], False),
            (["官方词", "雅迪", "大粪", "傻逼", "煞笔", "屎", "粪便", "儿歌", "老婆", "老公", "妈妈", "出生", "Ｔｉｔｌｅ", "title", long_str, "  EL  ", "el", ""], True),
            (["el", "GCMAlias"], True),
        )
        # 官方组不受垃圾词过滤影响；社区组过滤垃圾词、超长串、同曲名与大小写重复
        self.assertEqual(merged, ["官方词", "雅迪", "EL", "GCMAlias"])

    def test_propagate_cross_game_aliases_respects_artist_compatibility(self):
        catalog = {
            "maimai": [
                {
                    "game": "maimai",
                    "id": 1,
                    "title": "Shared Song",
                    "norm_title": "sharedsong",
                    "artist": "t+pazolite",
                    "aliases": ["共享外号", "舞萌独有"],
                },
                {
                    "game": "maimai",
                    "id": 2,
                    "title": "Homonym",
                    "norm_title": "homonym",
                    "artist": "Artist A",
                    "aliases": ["A的外号"],
                },
            ],
            "chunithm": [
                {
                    "game": "chunithm",
                    "id": 10,
                    "title": "Shared Song",
                    "norm_title": "sharedsong",
                    "artist": "t+pazolite",
                    "aliases": ["中二优先"],
                },
            ],
            "ongeki": [
                {
                    "game": "ongeki",
                    "id": 100,
                    "title": "Shared Song",
                    "norm_title": "sharedsong",
                    "artist": "t+pazolite",
                    "aliases": ["音击精选"],
                },
                {
                    "game": "ongeki",
                    "id": 101,
                    "title": "Homonym",
                    "norm_title": "homonym",
                    "artist": "Artist B",
                    "aliases": [],
                },
            ],
        }
        propagate_cross_game_aliases(catalog)
        geki_shared = catalog["ongeki"][0]
        self.assertEqual(geki_shared["aliases"], ["音击精选", "共享外号", "舞萌独有", "中二优先"])
        chu_shared = catalog["chunithm"][0]
        self.assertEqual(chu_shared["aliases"], ["中二优先", "共享外号", "舞萌独有", "音击精选"])
        # 同名异曲（曲师不一致）不串别名
        self.assertEqual(catalog["ongeki"][1]["aliases"], [])

    def test_yuzu_id_hit_does_not_mix_same_norm_title_and_p2_sanitizers(self):
        yuzu_raw = {
            "status_code": 200,
            "content": [
                {"SongID": 231, "Name": "Heartbeats", "Alias": ["心跳231", {"bad": 1}, True]},
                {"SongID": 331, "Name": "Heart Beats", "Alias": ["心跳331"]},
                {"SongID": "12.8", "Name": "BadFloat", "Alias": ["不应按ID命中"]},
                {"SongID": True, "Name": "BadBool", "Alias": ["不应按ID命中"]},
            ],
        }
        by_id, _ = parse_yuzu_aliases(yuzu_raw)
        self.assertEqual(by_id[231], ["心跳231"])
        self.assertNotIn(True, by_id)
        self.assertNotIn(12, by_id)

        lxns_songs = {
            "songs": [
                {"id": 231, "title": "Heartbeats", "difficulties": {}},
                {"id": 331, "title": "Heart Beats", "difficulties": {}},
            ]
        }
        otoge_mai = [{"title": "Heartbeats", "lev_mas": "13", "lev_mas_i": "13.0"}]
        catalog = build_maimai_catalog(lxns_songs, {}, {}, otoge_mai, yuzu_aliases=yuzu_raw)
        by_sid = {s["id"]: s for s in catalog}
        self.assertEqual(by_sid[231]["aliases"], ["心跳231"])
        self.assertEqual(by_sid[331]["aliases"], ["心跳331"])

        bom_tsv = "\ufeffPANDORA PARADOXXX\t白潘\n"
        self.assertEqual(parse_gcm_tsv_aliases(bom_tsv), {"pandoraparadoxxx": ["白潘"]})

    def test_cross_game_propagation_idempotent_and_no_empty_artist_bridge(self):
        catalog = {
            "maimai": [
                {"game": "maimai", "id": 1, "title": "X", "norm_title": "x", "artist": "A+B", "aliases": ["AB外号"]},
            ],
            "chunithm": [
                {"game": "chunithm", "id": 2, "title": "X", "norm_title": "x", "artist": "", "aliases": ["空曲师外号"]},
            ],
            "ongeki": [
                {"game": "ongeki", "id": 3, "title": "X", "norm_title": "x", "artist": "AB", "aliases": []},
            ],
        }
        propagate_cross_game_aliases(catalog)
        propagate_cross_game_aliases(catalog)
        # 存在曲师冲突 (A+B vs AB) 时，空曲师不作二跳桥梁，A+B 与 AB 互不串台
        self.assertEqual(catalog["maimai"][0]["aliases"], ["AB外号"])
        self.assertEqual(catalog["chunithm"][0]["aliases"], ["空曲师外号"])
        self.assertEqual(catalog["ongeki"][0]["aliases"], [])

    def test_search_songs_difficulty_filter_prioritizes_matching_chart_and_superscript_digit(self):
        catalog = {
            "ongeki": [
                {
                    "game": "ongeki",
                    "id": 1,
                    "arcade_id": "LAMIA",
                    "title": "LAMIA",
                    "norm_title": "lamia",
                    "aliases": ["拉米亚"],
                    "charts": [{"difficulty": 3, "difficulty_name": "MASTER", "level": "15", "jp_constant": 15.0}],
                },
                {
                    "game": "ongeki",
                    "id": 2,
                    "arcade_id": "(LUN) LAMIA",
                    "title": "LAMIA",
                    "norm_title": "lamia",
                    "aliases": ["拉米亚"],
                    "charts": [{"difficulty": 4, "difficulty_name": "LUNATIC", "level": "15+", "jp_constant": 15.5}],
                },
            ]
        }
        res = search_songs(catalog, "拉米亚", game="ongeki", difficulty="lunatic")
        self.assertIn("[音击 #2]", res.splitlines()[1])
        self.assertIn("LUNATIC Lv.15+", res)
        res_title = search_songs(catalog, "LAMIA", game="ongeki", difficulty="lunatic")
        self.assertIn("[音击 #2]", res_title.splitlines()[1])
        self.assertIn("LUNATIC Lv.15+", res_title)
        # 精确搜 (LUN) LAMIA 或数字 ID 仍最高优先
        res_arcade = search_songs(catalog, "(LUN) LAMIA", game="ongeki")
        self.assertIn("[音击 #2]", res_arcade.splitlines()[1])
        res_id = search_songs(catalog, "1", game="ongeki", difficulty="lunatic")
        self.assertIn("ID:1", res_id.splitlines()[0])
        # 上标数字不应触发 int() ValueError
        res_sup = search_songs(catalog, "²", game="ongeki")
        self.assertIn("未找到", res_sup)

    def test_curated_ongeki_aliases_asset_valid_and_loaded(self):
        asset_path = Path(__file__).resolve().parents[1] / "assets" / "ongeki_aliases.json"
        self.assertTrue(asset_path.exists())
        data = json.loads(asset_path.read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        self.assertGreaterEqual(len(data), 40)
        for required_title in ("Recollect Lines", "Apollo", "LAMIA", "ω4", "MarbleBlue.", "怨撃"):
            self.assertIn(required_title, data)

        arcade_geki = {
            "songs": [
                {
                    "songId": "Recollect Lines",
                    "title": "Recollect Lines",
                    "artist": "uma vs. モリモリあつし",
                    "sheets": [{"type": "std", "difficulty": "lunatic", "level": "15+", "internalLevelValue": 15.6, "noteCounts": {"total": 2500}}],
                }
            ]
        }
        geki = build_ongeki_catalog(arcade_geki, curated_aliases=data)
        self.assertIn("回忆线", geki[0]["aliases"])
        res = search_songs({"ongeki": geki}, "回忆线", game="ongeki")
        self.assertIn("Recollect Lines", res)
        self.assertIn("15.6", res)
        self.assertIn("物量2500", res)
        res_all = search_songs({"maimai": [], "chunithm": [], "ongeki": geki}, "回忆线", game="all")
        self.assertIn("Recollect Lines", res_all)

    def test_board_catalog_ignores_short_community_aliases(self):
        catalog = {
            "maimai": [
                {
                    "game": "maimai",
                    "id": 100,
                    "title": "Other Song",
                    "norm_title": "othersong",
                    "artist": "Someone",
                    "aliases": ["if", "el"],
                    "charts": [{"type": "dx", "difficulty": 3, "level": "13", "level_value": 13.0}],
                },
                {
                    "game": "maimai",
                    "id": 200,
                    "title": "If",
                    "norm_title": "if",
                    "artist": "Official",
                    "aliases": [],
                    "charts": [{"type": "dx", "difficulty": 3, "level": "12", "level_value": 12.0}],
                },
            ]
        }
        bc = BoardCatalog(catalog, "maimai")
        row = bc.enrich({"title": "If", "difficulty": 3, "type": "dx"})
        self.assertIsNotNone(row)
        self.assertEqual(row["canonical_song_id"], 200)
        self.assertEqual(row["title"], "If")

    async def test_refresh_all_loads_new_sources_and_degrades_gracefully(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = ChumaiCache(root)
            payloads = {
                URLS["arcade_mai"]: {"versions": [], "songs": [{"songId": "Shared", "title": "Shared", "artist": "Art", "sheets": []}]},
                URLS["arcade_chu"]: {"versions": [], "songs": []},
                URLS["arcade_geki"]: {"versions": [], "songs": [{"songId": "Shared", "title": "Shared", "artist": "Art", "sheets": [{"type": "std", "difficulty": "master", "level": "14", "internalLevelValue": 14.3}]}]},
                URLS["lxns_mai_songs"]: {"songs": [{"id": 10, "title": "Shared", "artist": "Art", "difficulties": {}}]},
                URLS["lxns_mai_aliases"]: {"aliases": []},
                URLS["yuzu_mai_aliases"]: {"status_code": 200, "content": [{"SongID": 10, "Name": "Shared", "Alias": ["柚子外号"]}]},
                URLS["lxns_chu_songs"]: {"songs": []},
                URLS["lxns_chu_aliases"]: {"aliases": []},
                URLS["community_chu_aliases"]: {"songs": [{"cid": "1", "aliases": ["测试中二"]}]},
                URLS["df_mai_stats"]: {},
                URLS["df_chu_music"]: [],
            }
            payloads.update(extra_payloads())
            text_payloads = {
                URLS["gcm_mai_aliases_en"]: "Shared\tMaiGCM\n",
                URLS["gcm_mai_aliases_ja"]: "Shared\tマイGCM\n",
                URLS["gcm_chu_aliases_en"]: "Chu\tChuGCM\n",
                URLS["gcm_chu_aliases_ja"]: "Chu\tチュウGCM\n",
                URLS["gcm_geki_aliases_en"]: "Shared\tGekiGCM\n",
                URLS["gcm_geki_aliases_ja"]: "Shared\tオンゲキGCM\n",
            }
            client = AsyncMock()
            client.fetch_iidx_bytes.side_effect = iidx_payloads().__getitem__
            client.fetch_json.side_effect = lambda url: payloads.get(url, {})
            client.fetch_text.side_effect = lambda url: text_payloads.get(url, "")

            summary = await cache.refresh_all(client, enable_jp_diff=False, enable_chunirec_stats=False)
            self.assertEqual(summary["errors"], {})
            geki_song = cache.find_song("ongeki", title="柚子外号")
            self.assertIsNotNone(geki_song)
            self.assertIn("GekiGCM", geki_song["aliases"])
            self.assertIn("柚子外号", geki_song["aliases"])
            self.assertGreaterEqual(summary["alias_stats"]["ongeki"]["songs"], 1)

            # 模拟 yuzu 返回 HTTP 200 错误体、community_chu_aliases 返回无效结构、gcm_geki_aliases_en 超时，均应保留旧缓存
            def fail_some_json(url):
                if url == URLS["yuzu_mai_aliases"]:
                    return {"code": 42}
                if url == URLS["community_chu_aliases"]:
                    return {"songs": None}
                return payloads.get(url, {})

            def fail_some_text(url):
                if url == URLS["gcm_geki_aliases_en"]:
                    raise TimeoutError("github down")
                return text_payloads.get(url, "")

            client.fetch_json.side_effect = fail_some_json
            client.fetch_text.side_effect = fail_some_text
            summary2 = await cache.refresh_all(client, enable_jp_diff=False, enable_chunirec_stats=False)
            self.assertEqual(
                set(summary2["errors"]),
                {"yuzu_mai_aliases", "community_chu_aliases", "gcm_geki_aliases_en"},
            )
            self.assertIsNotNone(cache.find_song("ongeki", title="柚子外号"))

    async def test_refresh_all_falls_back_to_raw_github_when_primary_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = ChumaiCache(Path(tmp))
            payloads = {
                URLS["arcade_mai"]: {"versions": [], "songs": []},
                URLS["arcade_chu"]: {"versions": [], "songs": [{"songId": "ChuSong", "title": "ChuSong", "artist": "Art", "sheets": []}]},
                URLS["arcade_geki"]: {"versions": [], "songs": [{"songId": "GekiSong", "title": "GekiSong", "artist": "Art", "sheets": []}]},
                URLS["lxns_mai_songs"]: {"songs": []},
                URLS["lxns_mai_aliases"]: {"aliases": []},
                URLS["yuzu_mai_aliases"]: {"status_code": 200, "content": [{"SongID": 1, "Name": "Other", "Alias": ["占位"]}]},
                URLS["lxns_chu_songs"]: {"songs": [{"id": 1, "title": "ChuSong", "artist": "Art", "difficulties": []}]},
                URLS["lxns_chu_aliases"]: {"aliases": []},
                FALLBACK_URLS["community_chu_aliases"]: {"songs": [{"cid": "1", "aliases": ["回退中二别名"]}]},
                URLS["df_mai_stats"]: {},
                URLS["df_chu_music"]: [],
            }
            payloads.update(extra_payloads())
            text_payloads = {
                URLS["gcm_mai_aliases_en"]: "Mai\tMaiEN\n",
                URLS["gcm_mai_aliases_ja"]: "Mai\tMaiJA\n",
                URLS["gcm_chu_aliases_en"]: "Chu\tChuEN\n",
                URLS["gcm_chu_aliases_ja"]: "Chu\tChuJA\n",
                FALLBACK_URLS["gcm_geki_aliases_en"]: "GekiSong\tFallbackGekiAlias\n",
                URLS["gcm_geki_aliases_ja"]: "GekiSong\tGekiJA\n",
            }

            def fetch_json_side_effect(url):
                if url == URLS["community_chu_aliases"]:
                    raise TimeoutError("jsdelivr timeout")
                return payloads.get(url, {})

            def fetch_text_side_effect(url):
                if url == URLS["gcm_geki_aliases_en"]:
                    raise TimeoutError("jsdelivr timeout")
                return text_payloads.get(url, "")

            client = AsyncMock()
            client.fetch_iidx_bytes.side_effect = iidx_payloads().__getitem__
            client.fetch_json.side_effect = fetch_json_side_effect
            client.fetch_text.side_effect = fetch_text_side_effect

            summary = await cache.refresh_all(client, enable_jp_diff=False, enable_chunirec_stats=False)
            self.assertEqual(summary["errors"], {})
            chu_song = cache.find_song("chunithm", title="回退中二别名")
            self.assertIsNotNone(chu_song)
            geki_song = cache.find_song("ongeki", title="FallbackGekiAlias")
            self.assertIsNotNone(geki_song)
