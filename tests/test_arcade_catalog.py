"""Offline fixtures for the three arcade-songs catalogs and source cache."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from extra_fixtures import extra_payloads, iidx_payloads

from core.cache import ChumaiCache
from core.lxns_client import URLS
from core.parsers import build_chunithm_catalog, build_maimai_catalog, build_ongeki_catalog, extract_arcade_versions
from core.query import search_songs


def arcade_song(title, song_id, sheets, version="NEW"):
    return {"songId": song_id, "title": title, "artist": "Artist", "category": "Original", "bpm": 180,
            "version": version, "releaseDate": "2026-01-01", "isNew": True, "imageName": f"{title}.jpg",
            "sheets": sheets}


def sheet(difficulty="master", kind="std", constant=14.7, total=1050, bell=0):
    return {"type": kind, "difficulty": difficulty, "level": "14+", "levelValue": 14.5,
            "internalLevelValue": constant, "noteDesigner": "Designer",
            "noteCounts": {"total": total, "bell": bell}, "regions": {"jp": True, "intl": False}}


class TestArcadeParsers(unittest.TestCase):
    def test_maimai_keeps_enrichment_and_adds_missing_song_and_sheet(self):
        lxns = {"songs": [{"id": 7, "title": "Shared", "difficulties": {"standard": [
            {"difficulty": 3, "level_value": 14.3}, {"difficulty": 2, "level_value": 12.9}]}}]}
        arcade = {"songs": [arcade_song("Shared", "external-id", [sheet(), sheet("expert", constant=None),
                            sheet(kind="dx")]), arcade_song("JP New", 9, [sheet("re:master")])]}
        df = {"charts": {"7": [{}, {}, {}, {"fit_diff": 14.52}]}}
        shared, new = build_maimai_catalog(lxns, {7: ["Alias"]}, df,
                                          [{"title": "Shared", "lev_mas_i": 14.6, "lev_exp_i": 13}], arcade)
        self.assertEqual(shared["id"], 7)
        self.assertEqual(shared["aliases"], ["Alias"])
        self.assertEqual(shared["image_name"], "Shared.jpg")
        self.assertEqual(shared["regions"], {"jp": True, "intl": False})
        self.assertEqual(shared["release_date"], "2026-01-01")
        self.assertTrue(shared["is_new"])
        master, expert, dx = shared["charts"]
        self.assertEqual((master["jp_constant"], master["jp_diff"], master["fit_diff"]), (14.7, 0.4, 14.52))
        self.assertEqual(expert["jp_constant"], 13)
        self.assertEqual((dx["type"], dx["notes_total"], dx["level_value"]), ("dx", 1050, None))
        self.assertTrue(new["jp_only"])
        self.assertEqual(new["charts"][0]["difficulty"], 4)

    def test_chunithm_arcade_only_receives_chunirec_and_deduplicates_otoge(self):
        arcade = {"songs": [arcade_song("JP New", "chuni/id", [sheet()]),
                            arcade_song("Also JP", 99, [sheet("ultima")])]}
        records = [{"title": "JP New", "difficulty": "mas", "sss_plus_pct": 42, "verdict": "same"}]
        shared, new = build_chunithm_catalog(None, None, None, [{"title": "JP New", "lev_mas_i": 14.6}],
                                              records, arcade)
        self.assertTrue(shared["jp_only"])
        self.assertEqual(shared["charts"][0]["jp_constant"], 14.7)
        self.assertEqual(shared["charts"][0]["chunirec"]["sss_plus_pct"], 42)
        self.assertEqual(shared["charts"][0]["notes_total"], 1050)
        self.assertEqual(new["charts"][0]["difficulty_name"], "ULTIMA")
        arcade_only = build_chunithm_catalog(None, None, None, None, records, arcade)[0]
        self.assertEqual(arcade_only["charts"][0]["chunirec"]["sss_plus_pct"], 42)

    def test_ongeki_and_ordered_versions(self):
        versions = [{"version": "old", "releaseDate": "2018-01-01"}, "bright"]
        data = {"versions": versions, "songs": [arcade_song("Geki", "geki/id", [
            *(sheet(d, kind="std") for d in ("basic", "advanced", "expert", "master")),
            sheet("master", kind="lunatic", constant=15, total=999, bell=123)], version="bright")]}
        song, = build_ongeki_catalog(data)
        self.assertEqual((song["game"], song["norm_title"], song["version"]), ("ongeki", "geki", "bright"))
        self.assertEqual([c["difficulty"] for c in song["charts"]], list(range(5)))
        lunatic = song["charts"][-1]
        self.assertEqual((lunatic["notes_total"], lunatic["bells"], lunatic["jp_constant"], lunatic["level_value"]),
                         (999, 123, 15, 14.5))
        self.assertTrue(lunatic["is_lunatic"])
        self.assertFalse(song["charts"][3]["is_lunatic"])
        self.assertEqual(extract_arcade_versions(data), [versions[0], {"version": "bright"}])
        self.assertEqual(extract_arcade_versions(None), [])
        text = search_songs({"ongeki": [song]}, "geki/id", "ongeki", "lunatic")
        self.assertIn("LUNATIC", text)
        self.assertIn("Bell:123", text)
        self.assertNotIn("MASTER", text)


class TestArcadeCache(unittest.IsolatedAsyncioTestCase):
    async def test_refresh_persists_all_sources_and_preserves_old_cache_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = ChumaiCache(root)
            payloads = {
                URLS[key]: {"versions": [{"version": key}], "songs": [arcade_song(key, i, [sheet()])]}
                for i, key in enumerate(("arcade_mai", "arcade_chu", "arcade_geki"), 1)
            }
            payloads[URLS["lxns_mai_songs"]] = {"songs": [{"title": "arcade_mai", "id": 101}]}
            payloads[URLS["lxns_mai_aliases"]] = {"101": ["Alias"]}
            payloads[URLS["yuzu_mai_aliases"]] = {"status_code": 200, "content": [{"SongID": 999, "Name": "Other", "Alias": ["Other"]}]}
            payloads[URLS["community_chu_aliases"]] = {"songs": [{"cid": "999", "aliases": ["Other"]}]}
            payloads.update(extra_payloads(sega_titles={"maimai": "arcade_mai", "chunithm": "arcade_chu",
                                                       "ongeki": "arcade_geki"}))
            client = AsyncMock()
            client.fetch_iidx_bytes.side_effect = iidx_payloads().__getitem__
            client.fetch_json.side_effect = lambda url: payloads.get(url, {})
            client.fetch_text.side_effect = lambda url: "Song\tAlias\n" if url.endswith(".tsv") else ""
            summary = await cache.refresh_all(client, enable_jp_diff=False, enable_chunirec_stats=False)
            self.assertEqual(summary["errors"], {})
            self.assertEqual([summary[f"{game}_songs"] for game in ("maimai", "chunithm", "ongeki")], [1, 1, 1])
            self.assertEqual(cache.catalog["versions"]["chunithm"], [{"version": "arcade_chu"}])
            self.assertIs(cache.find_song("maimai", 101), cache.find_song("maimai", title=" ALIAS "))
            self.assertEqual(cache.get_song_image_name("maimai", 101), "arcade_mai.jpg")
            self.assertEqual(cache.get_song_image_name("unknown", 101), "")
            for key in ("arcade_mai", "arcade_chu", "arcade_geki"):
                self.assertEqual(json.loads((root / "sources" / f"{key}.json").read_text()), payloads[URLS[key]])

            def fetch_partial(url):
                if url == URLS["arcade_mai"]:
                    raise TimeoutError("offline")
                if url == URLS["arcade_chu"]:
                    return {"message": "bad payload"}
                return payloads.get(url, {})

            client.fetch_json.side_effect = fetch_partial
            summary = await cache.refresh_all(client, enable_jp_diff=False, enable_chunirec_stats=False)
            self.assertEqual(set(summary["errors"]), {"arcade_mai", "arcade_chu"})
            self.assertEqual(cache.get_song_image_name("maimai", 101), "arcade_mai.jpg")
            reloaded = ChumaiCache(root)
            self.assertEqual(reloaded.load_from_disk(), {
                "maimai": 1, "chunithm": 1, "ongeki": 1, "sdvx": 1, "jubeat": 2, "gc": 1, "taiko": 2, "iidx": 1,
            })
            self.assertEqual(reloaded.get_song_image_name("chunithm", 2), "arcade_chu.jpg")
            fetched_text_urls = {call.args[0] for call in client.fetch_text.await_args_list}
            for key in ("chunirec_exp", "chunirec_mas", "chunirec_ult"):
                self.assertNotIn(URLS[key], fetched_text_urls)
