# -*- coding: utf-8 -*-
"""core.parsers 离线单元测试。"""

from __future__ import annotations

import unittest

from core.parsers import (
    build_chunithm_catalog,
    build_maimai_catalog,
    compute_chunirec_verdicts,
    normalize_title,
    parse_chunirec_html,
)

SAMPLE_CHUNIREC_HTML = """
<html><body>
<table>
  <tr>
    <th>Song title</th><th>Diff.</th><th>Lv.</th><th>Chart constant</th><th>Players</th>
    <th>MAX</th><th>SSS+</th><th>SSS</th><th>SS+</th><th>SS</th><th>S</th><th>AJ</th><th>FC</th>
    <th class="table-col-hidden">x</th><th class="table-col-hidden">y</th><th class="table-col-hidden">z</th>
  </tr>
  <tr>
    <td><a href="/music/abc">Test Song Alpha</a></td>
    <td>MAS</td><td>14</td><td><span>14.5</span></td><td>1,000</td>
    <td data-val="5"></td><td data-val="120"></td><td data-val="400"></td>
    <td data-val="650"></td><td data-val="800"></td><td data-val="950"></td>
    <td data-val="80"></td><td data-val="250"></td>
    <td class="table-col-hidden"></td><td class="table-col-hidden"></td><td class="table-col-hidden"></td>
  </tr>
  <tr>
    <td><a href="/music/def">Test Song Beta</a></td>
    <td>MAS</td><td>14</td><td><span>14.5</span></td><td>100</td>
    <td data-val="0"></td><td data-val="5"></td><td data-val="20"></td>
    <td data-val="40"></td><td data-val="60"></td><td data-val="80"></td>
    <td data-val="2"></td><td data-val="10"></td>
    <td class="table-col-hidden"></td><td class="table-col-hidden"></td><td class="table-col-hidden"></td>
  </tr>
</table>
</body></html>
"""


class TestParsers(unittest.TestCase):
    def test_normalize_title(self) -> None:
        self.assertEqual(normalize_title("  Ｐａｎｄｏｒａ　Paradoxxx!! "), "pandoraparadoxxx")
        self.assertEqual(normalize_title("???"), "???")
        self.assertEqual(normalize_title(""), "")

    def test_safe_number_guards_inf_nan(self) -> None:
        from core.parsers import _safe_float, _safe_int

        self.assertIsNone(_safe_float("inf"))
        self.assertIsNone(_safe_float("-inf"))
        self.assertIsNone(_safe_float("nan"))
        self.assertIsNone(_safe_int("inf"))
        self.assertIsNone(_safe_int("nan"))

    def test_parse_chunirec_html(self) -> None:
        rows = parse_chunirec_html(SAMPLE_CHUNIREC_HTML, "mas")
        self.assertEqual(len(rows), 2)
        first = rows[0]
        self.assertEqual(first["title"], "Test Song Alpha")
        self.assertEqual(first["difficulty"], "mas")
        self.assertEqual(first["constant"], 14.5)
        self.assertEqual(first["players"], 1000)
        self.assertAlmostEqual(first["sss_plus_pct"], 12.0)
        self.assertAlmostEqual(first["aj_pct"], 8.0)
        self.assertAlmostEqual(first["fc_pct"], 25.0)

    def test_compute_chunirec_verdicts(self) -> None:
        records = [
            {"title": "Hard", "constant": 14.5, "players": 500, "sss_pct": 30.0, "sss_plus_pct": 30.0},
            {"title": "Normal", "constant": 14.5, "players": 500, "sss_pct": 50.0, "sss_plus_pct": 10.0},
            {"title": "Easy", "constant": 14.5, "players": 500, "sss_pct": 68.0, "sss_plus_pct": 12.0},
            {"title": "LowSample", "constant": 14.5, "players": 50, "sss_pct": 10.0, "sss_plus_pct": 1.0},
        ]
        out = compute_chunirec_verdicts(records)
        by_title = {r["title"]: r for r in out}
        self.assertEqual(by_title["Hard"]["verdict"], "偏难/疑似诈称")
        self.assertEqual(by_title["Normal"]["verdict"], "符合定数")
        self.assertEqual(by_title["Easy"]["verdict"], "偏易/分奴雅迪")
        self.assertEqual(by_title["LowSample"]["verdict"], "样本不足")
        self.assertEqual(by_title["Normal"]["median_sss"], 50.0)
        self.assertEqual(by_title["Hard"]["sss_diff"], -20.0)

    def test_build_maimai_catalog(self) -> None:
        lxns_songs = {
            "songs": [
                {
                    "id": 834,
                    "title": "PANDORA PARADOXXX",
                    "artist": "削除",
                    "bpm": 150,
                    "difficulties": {
                        "standard": [
                            {
                                "type": "standard",
                                "difficulty": 3,
                                "level": "14+",
                                "level_value": 14.7,
                                "note_designer": "某谱师",
                                "notes": {"total": 1000, "tap": 600, "hold": 100, "slide": 200, "touch": 0, "break": 100},
                            }
                        ],
                        "dx": [
                            {
                                "type": "dx",
                                "difficulty": 3,
                                "level": "14",
                                "level_value": 14.2,
                                "note_designer": "DX谱师",
                                "notes": {"total": 900, "tap": 500, "hold": 100, "slide": 150, "touch": 100, "break": 50},
                            }
                        ],
                    },
                }
            ]
        }
        lxns_aliases = {"aliases": [{"song_id": 834, "aliases": ["白潘", "潘朵拉"]}]}
        df_stats = {
            "charts": {
                "834": [None, None, None, {"fit_diff": 15.05}],
                "10834": [None, None, None, {"fit_diff": 13.85}],
            }
        }
        otoge_mai = [
            {
                "title": "PANDORA PARADOXXX",
                "lev_mas": "14+",
                "lev_mas_i": "14.9",
                "dx_lev_mas": "14",
                "dx_lev_mas_i": "14.1",
            },
            {
                "title": "JP Exclusive Mai",
                "artist": "JP Artist",
                "dx_lev_mas": "14",
                "dx_lev_mas_i": "14.4",
                "dx_lev_mas_notes": "888",
                "dx_lev_mas_designer": "JP Charter",
            },
        ]
        catalog = build_maimai_catalog(lxns_songs, lxns_aliases, df_stats, otoge_mai)
        self.assertEqual(len(catalog), 2)

        cn_song = catalog[0]
        self.assertFalse(cn_song["jp_only"])
        self.assertEqual(cn_song["aliases"], ["白潘", "潘朵拉"])
        std_c = [c for c in cn_song["charts"] if c["type"] == "standard"][0]
        dx_c = [c for c in cn_song["charts"] if c["type"] == "dx"][0]
        self.assertEqual(std_c["fit_verdict"], "疑似诈称")
        self.assertEqual(std_c["jp_diff"], 0.2)
        self.assertIn("日服升 +0.2 -> 14.9", std_c["jp_diff_label"])
        self.assertEqual(dx_c["fit_verdict"], "疑似雅迪/分奴曲")
        self.assertEqual(dx_c["jp_diff"], -0.1)

        jp_song = catalog[1]
        self.assertTrue(jp_song["jp_only"])
        self.assertEqual(jp_song["charts"][0]["jp_constant"], 14.4)

    def test_build_chunithm_catalog(self) -> None:
        lxns_songs = {
            "songs": [
                {
                    "id": 3,
                    "title": "Test Song Alpha",
                    "artist": "Composer",
                    "bpm": 180,
                    "difficulties": [
                        {
                            "difficulty": 3,
                            "level": "14",
                            "level_value": 14.3,
                            "note_designer": "",
                        }
                    ],
                }
            ]
        }
        lxns_aliases = {"aliases": [{"song_id": 3, "aliases": ["测试阿尔法"]}]}
        df_chu = [
            {
                "id": 3,
                "charts": [None, None, None, {"combo": 1234, "charter": "水鱼谱师"}],
            }
        ]
        otoge_chu = [
            {
                "id": "3",
                "title": "Test Song Alpha",
                "lev_mas": "14+",
                "lev_mas_i": "14.5",
                "lev_mas_notes": "1234",
                "lev_mas_notes_tap": "700",
                "lev_mas_notes_hold": "100",
                "lev_mas_notes_slide": "200",
                "lev_mas_notes_air": "150",
                "lev_mas_notes_flick": "84",
                "lev_mas_designer": "otoge谱师",
            },
            {
                "id": "9999",
                "title": "JP Exclusive Chu",
                "lev_ult": "15",
                "lev_ult_i": "15.1",
                "lev_ult_notes": "2000",
                "lev_ult_designer": "ULT谱师",
            },
        ]
        chunirec = [
            {
                "title": "Test Song Alpha",
                "difficulty": "mas",
                "constant": 14.5,
                "players": 1000,
                "sss_plus_pct": 12.0,
                "sss_pct": 40.0,
                "aj_pct": 8.0,
                "fc_pct": 25.0,
            }
        ]
        catalog = build_chunithm_catalog(lxns_songs, lxns_aliases, df_chu, otoge_chu, chunirec)
        self.assertEqual(len(catalog), 2)

        cn_song = catalog[0]
        self.assertFalse(cn_song["jp_only"])
        mas = cn_song["charts"][0]
        self.assertEqual(mas["combo"], 1234)
        self.assertEqual(mas["note_designer"], "水鱼谱师")
        self.assertEqual(mas["jp_diff"], 0.2)
        self.assertEqual(mas["notes"]["air"], 150)
        self.assertIsNotNone(mas["chunirec"])
        self.assertEqual(mas["chunirec"]["sss_plus_pct"], 12.0)

        jp_song = catalog[1]
        self.assertTrue(jp_song["jp_only"])
        self.assertEqual(jp_song["charts"][0]["difficulty_name"], "ULTIMA")


if __name__ == "__main__":
    unittest.main()
