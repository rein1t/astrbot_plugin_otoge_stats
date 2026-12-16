# -*- coding: utf-8 -*-
"""core.leaderboard 定数区间解析与中二日服鸟率/鸟加率排行榜单元测试。"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from core.leaderboard import (
    parse_chuni_rank_args,
    parse_constant_filter,
    query_chuni_rate_rank,
    resolve_rank_limit,
)


def _sample_catalog() -> dict:
    return {
        "maimai": [],
        "chunithm": [
            {
                "id": 1001,
                "title": "SongAlpha",
                "artist": "ArtistA",
                "bpm": 180,
                "genre": "ORIGINAL",
                "charts": [
                    {
                        "difficulty": 3,
                        "level_value": 14.5,
                        "jp_constant": 14.6,
                        "combo": 1200,
                        "chunirec": {
                            "constant": 14.6,
                            "players": 5000,
                            "sss_plus_pct": 42.5,
                            "sss_pct": 71.0,
                            "aj_pct": 8.2,
                            "fc_pct": 19.5,
                            "verdict": "偏易/分奴雅迪",
                        },
                    }
                ],
            },
            {
                "id": 1002,
                "title": "SongBeta",
                "artist": "ArtistB",
                "bpm": 200,
                "genre": "VARIETY",
                "charts": [
                    {
                        "difficulty": 3,
                        "level_value": 14.8,
                        "jp_constant": 14.8,
                        "combo": 1550,
                        "chunirec": {
                            "constant": 14.8,
                            "players": 4200,
                            "sss_plus_pct": 12.0,
                            "sss_pct": 38.0,
                            "aj_pct": 1.1,
                            "fc_pct": 4.5,
                            "verdict": "偏难/疑似诈称",
                        },
                    },
                    {
                        "difficulty": 2,
                        "level_value": 13.4,
                        "jp_constant": 13.4,
                        "combo": 980,
                        "chunirec": {
                            "constant": 13.4,
                            "players": 6000,
                            "sss_plus_pct": 55.0,
                            "sss_pct": 80.2,
                            "aj_pct": 15.0,
                            "fc_pct": 32.0,
                            "verdict": "偏易/分奴雅迪",
                        },
                    },
                ],
            },
            {
                "id": 1003,
                "title": "SongTieHighPlayers",
                "artist": "ArtistC",
                "bpm": 190,
                "genre": "GEKIMAI",
                "charts": [
                    {
                        "difficulty": 4,
                        "level_value": None,
                        "jp_constant": None,
                        "combo": 1666,
                        "chunirec": {
                            "constant": 14.9,
                            "players": 8000,
                            "sss_plus_pct": 42.5,
                            "sss_pct": 68.0,
                            "aj_pct": 6.5,
                            "fc_pct": 16.0,
                            "verdict": "符合定数",
                        },
                    }
                ],
            },
            {
                "id": 1004,
                "title": "SongExact140",
                "artist": "ArtistD",
                "bpm": 165,
                "genre": "POPS & ANIME",
                "charts": [
                    {
                        "difficulty": 3,
                        "level_value": 14.0,
                        "jp_constant": 14.0,
                        "combo": 1100,
                        "chunirec": {
                            "constant": 14.0,
                            "players": 3000,
                            "sss_plus_pct": 35.0,
                            "sss_pct": 66.0,
                            "aj_pct": 5.0,
                            "fc_pct": 12.0,
                            "verdict": "符合定数",
                        },
                    }
                ],
            },
            {
                "id": 1005,
                "title": "SongZeroPlayers",
                "artist": "ArtistE",
                "bpm": 150,
                "genre": "ORIGINAL",
                "charts": [
                    {
                        "difficulty": 3,
                        "level_value": 14.7,
                        "jp_constant": 14.7,
                        "combo": 1000,
                        "chunirec": {
                            "constant": 14.7,
                            "players": 0,
                            "sss_plus_pct": 99.0,
                            "sss_pct": 99.0,
                            "aj_pct": 50.0,
                            "fc_pct": 70.0,
                            "verdict": "样本不足",
                        },
                    }
                ],
            },
        ],
    }


class TestLeaderboard(unittest.TestCase):
    def test_parse_constant_filter(self) -> None:
        exact = parse_constant_filter("13.4")
        self.assertEqual(exact["mode"], "exact")
        self.assertEqual(exact["label"], "13.4")
        self.assertAlmostEqual(exact["target"], 13.4)

        rng_int = parse_constant_filter("14")
        self.assertEqual(rng_int["mode"], "range")
        self.assertEqual(rng_int["label"], "14.0–14.4")
        self.assertTrue(rng_int["low"] <= 14.0 <= rng_int["high"])
        self.assertTrue(rng_int["low"] <= 14.4 <= rng_int["high"])
        self.assertFalse(rng_int["low"] <= 14.5 <= rng_int["high"])

        for spec in ("14+", "14＋", " 14+ "):
            rng_plus = parse_constant_filter(spec)
            self.assertEqual(rng_plus["mode"], "range")
            self.assertEqual(rng_plus["label"], "14.5–14.9")
            self.assertTrue(rng_plus["low"] <= 14.5 <= rng_plus["high"])
            self.assertTrue(rng_plus["low"] <= 14.9 <= rng_plus["high"])
            self.assertFalse(rng_plus["low"] <= 14.4 <= rng_plus["high"])

        for bad in ("", "abc", "14.25", "0", "-14", "14++"):
            with self.assertRaises(ValueError):
                parse_constant_filter(bad)

    def test_query_chuni_rate_rank_desc_asc_and_tiebreak(self) -> None:
        cat = _sample_catalog()

        # 14+ 正序（鸟加率从高到低），并列 42.5% 时按 players 降序（8000 > 5000）
        res_desc = query_chuni_rate_rank(cat, "14+", metric="sss_plus", order="desc", limit=10)
        self.assertEqual(res_desc["constant_label"], "14.5–14.9")
        self.assertEqual(res_desc["total_count"], 3)
        self.assertEqual(res_desc["shown_count"], 3)
        self.assertEqual(res_desc["top_rate"], 42.5)
        self.assertEqual(res_desc["median_rate"], 42.5)
        self.assertEqual(
            [x["title"] for x in res_desc["items"]],
            ["SongTieHighPlayers", "SongAlpha", "SongBeta"],
        )
        # 未確定曲（level_value=None）靠 chunirec.constant=14.9 入榜
        self.assertEqual(res_desc["items"][0]["ds"], 14.9)
        self.assertEqual(res_desc["items"][0]["diff"], "ULT")

        # 14+ 倒序（鸟率从低到高）
        res_asc = query_chuni_rate_rank(cat, "14+", metric="sss", order="asc", limit=10)
        self.assertEqual(res_asc["metric_label"], "鸟率")
        self.assertEqual(res_asc["top_rate"], 38.0)
        self.assertEqual(
            [x["title"] for x in res_asc["items"]],
            ["SongBeta", "SongTieHighPlayers", "SongAlpha"],
        )
        self.assertEqual(res_asc["items"][2]["verdict"], "雅迪")
        self.assertEqual(res_asc["items"][0]["verdict"], "诈称")

        # 13.4 精准定数 + EXP 难度过滤
        res_exact = query_chuni_rate_rank(cat, "13.4", metric="sss", order="desc", difficulty="exp")
        self.assertEqual(res_exact["total_count"], 1)
        self.assertEqual(res_exact["items"][0]["title"], "SongBeta")
        self.assertEqual(res_exact["items"][0]["diff"], "EXP")

        # 14 整数区间（14.0–14.4）
        res_14 = query_chuni_rate_rank(cat, "14", metric="sss_plus", order="desc")
        self.assertEqual(res_14["total_count"], 1)
        self.assertEqual(res_14["items"][0]["title"], "SongExact140")

    def test_conf_schema_chuni_rank_limit_and_hint(self) -> None:
        schema_path = Path(__file__).resolve().parent.parent / "_conf_schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertIn("chuni_rank_limit", schema)
        self.assertEqual(schema["chuni_rank_limit"]["default"], 10)
        self.assertEqual(schema["chuni_rank_limit"]["slider"], {"min": 3, "max": 30, "step": 1})
        self.assertIn("雅迪", schema["enable_chunirec_stats"]["hint"])
        self.assertNotIn("逆诈称", schema["enable_chunirec_stats"]["hint"])

    def test_resolve_rank_limit(self) -> None:
        # 未提数量但 LLM 擅自传 15 -> 拦截并回退面板配置 10
        self.assertEqual(resolve_rank_limit("中二14+鸟加率排行", 15, 10), 10)
        self.assertEqual(resolve_rank_limit("13.4 最雅迪的歌", 15, 10), 10)
        # 定数 14 但 LLM 误传 14 -> 拦截并回退 10
        self.assertEqual(resolve_rank_limit("14 鸟率排行", 14, 10), 10)
        self.assertEqual(resolve_rank_limit("14+ 鸟率倒序", 14, 10), 10)
        # 原话明确指定具体数量 -> 采用并夹紧到 1..30
        self.assertEqual(resolve_rank_limit("14+ 鸟加率前20", 20, 10), 20)
        self.assertEqual(resolve_rank_limit("14.0 鸟率来5首", 5, 10), 5)
        self.assertEqual(resolve_rank_limit("14+ top15", 15, 10), 15)
        self.assertEqual(resolve_rank_limit("14+ 倒数前8", 8, 10), 8)
        self.assertEqual(resolve_rank_limit("14+ 鸟加率前十", 10, 5), 10)
        self.assertEqual(resolve_rank_limit("14+ 鸟加率前50", 50, 10), 30)
        # requested_limit <= 0 时即使原话提了数量也遵守面板配置
        self.assertEqual(resolve_rank_limit("14+ 鸟加率前20", 0, 10), 10)

    def test_parse_constant_range_and_cmd_args(self) -> None:
        r = parse_constant_filter("14.7-14.9")
        self.assertEqual(r["mode"], "range")
        self.assertEqual(r["label"], "14.7–14.9")
        with self.assertRaises(ValueError):
            parse_constant_filter("15.0-14.0")

        p1 = parse_chuni_rank_args("14.7 最高 15", default_metric="sss", default_limit=10)
        self.assertEqual(p1, {"constant": "14.7", "metric": "sss", "order": "desc", "difficulty": "", "limit": 15})

        p2 = parse_chuni_rank_args("14+ 最低 ult 20", default_metric="sss_plus", default_limit=10)
        self.assertEqual(p2, {"constant": "14+", "metric": "sss_plus", "order": "asc", "difficulty": "ult", "limit": 20})

        p3 = parse_chuni_rank_args("１４．７－１４．９ sss+ 低 8", default_metric="sss", default_limit=10)
        self.assertEqual(p3, {"constant": "14.7-14.9", "metric": "sss_plus", "order": "asc", "difficulty": "", "limit": 8})

        p4 = parse_chuni_rank_args("14 5", default_metric="sss", default_limit=10)
        self.assertEqual(p4, {"constant": "14", "metric": "sss", "order": "desc", "difficulty": "", "limit": 5})

        with self.assertRaises(ValueError):
            parse_chuni_rank_args("", default_metric="sss", default_limit=10)
        with self.assertRaises(ValueError):
            parse_chuni_rank_args("14+ unknown_tok", default_metric="sss", default_limit=10)


if __name__ == "__main__":
    unittest.main()
