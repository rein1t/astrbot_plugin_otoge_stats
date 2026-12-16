# -*- coding: utf-8 -*-
"""core.query 离线单元测试。"""

from __future__ import annotations

import unittest

from core.query import (
    build_profile_card_data,
    search_songs,
    summarize_chunithm_profile,
    summarize_maimai_profile,
)


class TestQuery(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = {
            "maimai": [
                {
                    "game": "maimai",
                    "id": 834,
                    "title": "PANDORA PARADOXXX",
                    "norm_title": "pandoraparadoxxx",
                    "artist": "削除",
                    "bpm": 150,
                    "aliases": ["白潘", "潘朵拉"],
                    "jp_only": False,
                    "charts": [
                        {
                            "type": "standard",
                            "difficulty": 3,
                            "difficulty_name": "MASTER",
                            "level": "14+",
                            "level_value": 14.7,
                            "jp_constant": 14.9,
                            "jp_diff": 0.2,
                            "jp_diff_label": "日服升 +0.2 -> 14.9",
                            "note_designer": "谱师A",
                            "notes": {"total": 1000, "tap": 600, "hold": 100, "slide": 200, "touch": 0, "break": 100},
                            "fit_diff": 15.05,
                            "fit_delta": 0.35,
                            "fit_verdict": "疑似诈称",
                        },
                        {
                            "type": "standard",
                            "difficulty": 4,
                            "difficulty_name": "Re:MASTER",
                            "level": "15",
                            "level_value": 15.0,
                            "jp_constant": 15.0,
                            "jp_diff": 0.0,
                            "jp_diff_label": "与国服一致 (15.0)",
                            "note_designer": "谱师B",
                            "notes": None,
                            "fit_diff": 15.0,
                            "fit_delta": 0.0,
                            "fit_verdict": "符合定数",
                        },
                    ],
                },
                {
                    "game": "maimai",
                    "id": None,
                    "title": "JP New Song",
                    "norm_title": "jpnewsong",
                    "artist": "JP",
                    "bpm": 190,
                    "aliases": [],
                    "jp_only": True,
                    "charts": [
                        {
                            "type": "dx",
                            "difficulty": 3,
                            "difficulty_name": "MASTER",
                            "level": "14",
                            "level_value": None,
                            "jp_constant": 14.4,
                            "jp_diff": None,
                            "jp_diff_label": "日服定数 14.4",
                            "note_designer": "JP",
                            "notes": {"total": 888},
                            "fit_diff": None,
                            "fit_delta": None,
                            "fit_verdict": "",
                        }
                    ],
                },
            ],
            "chunithm": [
                {
                    "game": "chunithm",
                    "id": 3,
                    "title": "Test Song Alpha",
                    "norm_title": "testsongalpha",
                    "artist": "Composer",
                    "bpm": 180,
                    "aliases": ["测试阿尔法"],
                    "jp_only": False,
                    "charts": [
                        {
                            "difficulty": 3,
                            "difficulty_name": "MASTER",
                            "level": "14",
                            "level_value": 14.3,
                            "jp_constant": 14.5,
                            "jp_diff": 0.2,
                            "jp_diff_label": "日服升 +0.2 -> 14.5",
                            "note_designer": "水鱼谱师",
                            "combo": 1234,
                            "notes": {"total": 1234, "tap": 700, "hold": 100, "slide": 200, "air": 150, "flick": 84},
                            "chunirec": {
                                "sss_pct": 35.0,
                                "sss_plus_pct": 12.0,
                                "aj_pct": 8.0,
                                "fc_pct": 25.0,
                                "players": 1000,
                                "verdict": "偏难/疑似诈称",
                            },
                        }
                    ],
                }
            ],
        }

    def test_search_by_alias_and_id(self) -> None:
        res_alias = search_songs(self.catalog, "白潘")
        self.assertIn("PANDORA PARADOXXX", res_alias)
        self.assertIn("疑似诈称", res_alias)
        self.assertIn("日服升 +0.2 -> 14.9", res_alias)

        res_dx_id = search_songs(self.catalog, "10834", game="maimai", difficulty="remas")
        self.assertIn("Re:MASTER", res_dx_id)
        self.assertNotIn("14.7", res_dx_id)

    def test_search_chunithm_and_jp_only(self) -> None:
        res_chu = search_songs(self.catalog, "测试阿尔法", game="chunithm")
        self.assertIn("chunirec(1000人)", res_chu)
        self.assertIn("鸟35.0%", res_chu)
        self.assertIn("偏难/疑似诈称", res_chu)

        res_jp = search_songs(self.catalog, "JP New Song")
        self.assertIn("仅日服", res_jp)
        self.assertIn("日服定数 14.4", res_jp)

    def test_search_not_found(self) -> None:
        res = search_songs(self.catalog, "不存在的歌名xyz")
        self.assertIn("未找到", res)

    def test_summarize_maimai_profile(self) -> None:
        player = {"name": "NaixiPlayer", "rating": 15230}
        # 真实落雪 /bests Score 不含 level_value / ds，依赖 catalog 回查与 level 字符串兜底
        b35 = [
            {
                "song_id": 834 if i == 0 else 9000 + i,
                "song_name": f"OldSong{i}",
                "type": "standard",
                "level": "14+" if i < 10 else "13+",
                "level_index": 3,
                "achievements": 100.65 if i < 15 else 100.15,
                "dx_rating": "318.4" if i == 0 else 318 - i,
                "fc": "ap+" if i < 3 else ("fc+" if i < 10 else ""),
                "fs": "fdx" if i == 0 else "",
            }
            for i in range(35)
        ]
        b15 = [
            {
                "song_id": 9500 + i,
                "song_name": f"NewSong{i}",
                "type": "dx",
                "level": "13+",
                "level_index": 3,
                "achievements": 99.8,
                "dx_rating": 280 - i,
                "fc": "",
                "fs": "",
            }
            for i in range(15)
        ]
        summary = summarize_maimai_profile(player, {"standard": b35, "dx": b15}, catalog=self.catalog)
        self.assertIn("NaixiPlayer", summary)
        self.assertIn("15230", summary)
        self.assertIn("新曲池是当前主要短板", summary)
        self.assertIn("【旧曲 B35】35首", summary)
        self.assertIn("【新曲 B15】15首", summary)
        self.assertIn("14.5+(10)", summary)  # song_id 834 查到 14.7，其余 9 首 "14+" 兜底 14.6
        self.assertIn("13.5-13.9(15)", summary)
        self.assertIn("未封顶推分潜力", summary)
        self.assertNotIn("OldSong0(14.7", summary)  # 已封顶(100.65%)不得出现在推分建议中
        self.assertIn("OldSong0[SD MAS 14.7] 100.6500% AP+/FDX (318) [已满RA封顶]", summary)
        self.assertIn("【封顶铁律，绝不可编造】", summary)
        self.assertIn("绝不存在 100.7%/100.8% 才封顶的说法", summary)
        self.assertNotIn("chumai_render_review_card", summary)
        self.assertNotIn("锐评", summary)
        self.assertNotIn("强制出图", summary)

    def test_summarize_chunithm_profile(self) -> None:
        player = {"name": "ChuPlayer", "rating": 16.45, "over_power": 125000.5}
        # 真实落雪中二 Score 不含 level_value / ds，且严格分离 new_bests(N20) 与 selections(S10)
        b30 = [
            {
                "id": 3 if i == 0 else 8000 + i,
                "song_name": f"ChuOld{i}",
                "level": "15" if i < 5 else "14+",
                "level_index": 3,
                "score": 1009200 if i < 12 else 1008000,
                "rating": 16.65 - i * 0.01,
                "full_combo": "alljusticecritical" if i < 4 else ("fullcombo" if i < 10 else "none"),
            }
            for i in range(30)
        ]
        n20 = [
            {
                "id": 8500 + i,
                "song_name": f"ChuNew{i}",
                "level": "14",
                "level_index": 3,
                "score": 1007800,
                "rating": 16.10 - i * 0.01,
                "full_combo": "0",
            }
            for i in range(20)
        ]
        s10 = [
            {
                "id": 8800,
                "song_name": "ChuS10Potential",
                "level": "14+",  # 兜底 14.6, 满潜 16.75 > B30 地板 16.36
                "level_index": 3,
                "score": 1005500,
                "rating": 16.15,
                "full_combo": "none",
            },
            {
                "id": 8801,
                "song_name": "ChuS10Capped",
                "level": "14+",
                "level_index": 3,
                "score": 1009100,
                "rating": 16.75,
                "full_combo": "alljustice",
            },
        ]
        summary = summarize_chunithm_profile(
            player, {"bests": b30, "new_bests": n20, "selections": s10}, catalog=self.catalog
        )
        self.assertIn("ChuPlayer", summary)
        self.assertIn("16.45", summary)
        self.assertIn("新曲池推分空间更大", summary)
        self.assertIn("【旧曲 B30】30首", summary)
        self.assertIn("【新曲 N20】20首", summary)
        self.assertIn("【旧曲候补 S10（不计入总分）】共 2 首", summary)
        self.assertIn("15.0+(4)", summary)  # id=3 回查曲库得 14.3，其余 4 首 "15" 兜底 15.0
        self.assertIn("ChuOld0[MAS 14.3]", summary)
        self.assertIn("AJ 4 / FC+ 10", summary)  # "none" 与 "0" 不得计入 FC
        self.assertIn("ChuS10Potential", summary)
        self.assertNotIn("ChuS10Capped", summary)  # 已封顶不得出现在 S10 推荐中
        self.assertNotIn("ChuOld0(14.3", summary)  # 已封顶不得出现在推分建议中
        self.assertIn("ChuOld0[MAS 14.3] 1009200 ALLJUSTICECRITICAL (16.65) [已满RA封顶]", summary)
        self.assertIn("【封顶铁律，绝不可编造】", summary)
        self.assertIn("中二只要 ≥ 1,009,000（鸟加）即彻底封顶（+2.15）", summary)
        self.assertNotIn("chumai_render_review_card", summary)
        self.assertNotIn("锐评", summary)
        self.assertNotIn("强制出图", summary)

    def test_summarize_chunithm_selections_never_mixed_into_n20(self) -> None:
        player = {"name": "NoNewPlayer", "rating": 15.50}
        b30 = [{"id": 8001, "song_name": "Old1", "level": "14", "level_index": 3, "score": 1008000, "rating": 16.00}]
        s10 = [{"id": 8800, "song_name": "OnlyS10", "level": "14+", "level_index": 3, "score": 1006000, "rating": 15.90}]
        summary = summarize_chunithm_profile(player, {"bests": b30, "selections": s10}, catalog=self.catalog)
        self.assertIn("【新曲 N20】暂无上榜曲目", summary)
        self.assertIn("【旧曲候补 S10（不计入总分）】共 1 首", summary)
        self.assertIn("OnlyS10", summary)

    def test_b50_quality_highlights_and_prompt_rules(self) -> None:
        mai_catalog = {
            "maimai": [
                {
                    "game": "maimai",
                    "id": 101,
                    "title": "HardBoss",
                    "charts": [
                        {
                            "type": "standard",
                            "difficulty": 3,
                            "level_value": 14.5,
                            "fit_diff": 14.85,
                            "avg": 98.2,
                        }
                    ],
                },
                {
                    "game": "maimai",
                    "id": 102,
                    "title": "AvgBeater",
                    "charts": [
                        {
                            "type": "dx",
                            "difficulty": 3,
                            "level_value": 14.0,
                            "fit_diff": 14.0,
                            "avg": 99.1,
                        }
                    ],
                },
                {
                    "game": "maimai",
                    "id": 103,
                    "title": "WaterScore",
                    "charts": [
                        {
                            "type": "standard",
                            "difficulty": 3,
                            "level_value": 14.2,
                            "fit_diff": 13.8,
                            "avg": 100.1,
                        }
                    ],
                },
            ],
            "chunithm": [
                {
                    "game": "chunithm",
                    "id": 201,
                    "title": "ChuHard",
                    "charts": [
                        {
                            "difficulty": 3,
                            "level_value": 14.7,
                            "chunirec": {
                                "sss_pct": 22.0,
                                "sss_diff": -15.5,
                                "sss_plus_pct": 8.0,
                                "sss_plus_diff": -10.5,
                                "verdict": "偏难/疑似诈称",
                            },
                        }
                    ],
                },
                {
                    "game": "chunithm",
                    "id": 202,
                    "title": "ChuWater",
                    "charts": [
                        {
                            "difficulty": 3,
                            "level_value": 14.5,
                            "chunirec": {
                                "sss_pct": 68.0,
                                "sss_diff": 14.0,
                                "sss_plus_pct": 35.0,
                                "sss_plus_diff": 12.0,
                                "verdict": "偏易/分奴雅迪",
                            },
                        }
                    ],
                },
            ],
        }

        mai_summary = summarize_maimai_profile(
            {"name": "P1", "rating": 15100},
            {
                "standard": [
                    {"song_id": 101, "song_name": "HardBoss", "type": "standard", "level_index": 3, "achievements": 100.2, "dx_rating": 313},
                    {"song_id": 103, "song_name": "WaterScore", "type": "standard", "level_index": 3, "achievements": 100.6, "dx_rating": 318},
                ],
                "dx": [
                    {"song_id": 102, "song_name": "AvgBeater", "type": "dx", "level_index": 3, "achievements": 100.1, "dx_rating": 302},
                ],
            },
            catalog=mai_catalog,
            source_note="数据源：水鱼（双源择优：落雪 15000 vs 水鱼 15100）",
        )
        self.assertIn("数据源：水鱼（双源择优：落雪 15000 vs 水鱼 15100）", mai_summary)
        self.assertIn("【B50 含金量标记】硬核亮点曲 2 首 | 分奴水曲 1 首", mai_summary)
        self.assertIn("HardBoss", mai_summary)
        self.assertIn("AvgBeater", mai_summary)
        self.assertIn("WaterScore", mai_summary)
        self.assertNotIn("==核心曲名/定数/推分收益==", mai_summary)
        self.assertNotIn("chumai_render_review_card", mai_summary)
        self.assertNotIn("锐评", mai_summary)

        chu_summary = summarize_chunithm_profile(
            {"name": "P2", "rating": 16.5},
            {
                "bests": [
                    {"id": 201, "song_name": "ChuHard", "level_index": 3, "score": 1008500, "rating": 16.75},
                ],
                "new_bests": [
                    {"id": 202, "song_name": "ChuWater", "level_index": 3, "score": 1009100, "rating": 16.65},
                ],
            },
            catalog=mai_catalog,
        )
        self.assertIn("【B50 含金量标记】硬核/诈称亮点 1 首 | 分奴雅迪 1 首", chu_summary)
        self.assertIn("鸟率22.0%", chu_summary)
        self.assertIn("ChuHard", chu_summary)
        self.assertIn("ChuWater", chu_summary)
        self.assertNotIn("==核心曲名/定数/推分收益==", chu_summary)
        self.assertNotIn("chumai_render_review_card", chu_summary)
        self.assertNotIn("锐评", chu_summary)
        self.assertNotIn("逆诈称", chu_summary)

    def test_build_profile_card_data_maimai_and_chunithm_s10(self) -> None:
        mai_card = build_profile_card_data(
            "maimai",
            {"name": "CardMai", "rating": 15280},
            {
                "standard": [
                    {"song_id": 834, "song_name": "PANDORA PARADOXXX", "type": "standard", "level_index": 3, "achievements": 100.75, "dx_rating": 329},
                    {"song_id": 10835, "song_name": "LowStd", "type": "standard", "level_index": 3, "achievements": 99.6, "dx_rating": 290},
                ],
                "dx": [
                    {"song_id": 11500, "song_name": "NewPushDX", "type": "dx", "level_index": 3, "level": "14", "achievements": 99.8, "dx_rating": 295},
                ],
            },
            catalog=self.catalog,
            source_note="数据源：落雪",
        )
        self.assertEqual(mai_card["header"]["rating_band"], "15200-15399")
        self.assertEqual(len(mai_card["sections"]), 4)
        hl_sec = [s for s in mai_card["sections"] if s["key"] == "highlights"][0]
        self.assertTrue(any("拟合定数" in it["sub_info"] for it in hl_sec["items"]))
        push_sec = [s for s in mai_card["sections"] if s["key"] == "push"][0]
        self.assertTrue(len(push_sec["items"]) >= 1)
        self.assertTrue(any(it["song_id"] == 1500 for it in push_sec["items"]))  # 11500 % 10000
        self.assertTrue(any(it["badge"] == "SSS+" for it in hl_sec["items"]))
        self.assertTrue(all("AP" not in it["reason"] for it in push_sec["items"]))
        # 100.0%~100.4999% 应显示 SSS
        mai_sss_card = build_profile_card_data(
            "maimai",
            {"name": "CardMai2", "rating": 15000},
            {
                "standard": [
                    {"song_id": 834, "song_name": "PANDORA PARADOXXX", "type": "standard", "level_index": 3, "achievements": 100.25, "dx_rating": 310},
                ],
                "dx": [],
            },
            catalog=self.catalog,
        )
        mai_sss_hl = [s for s in mai_sss_card["sections"] if s["key"] == "highlights"][0]
        self.assertTrue(any(it["badge"] == "SSS" for it in mai_sss_hl["items"]))

        chu_card = build_profile_card_data(
            "chunithm",
            {"name": "CardChu", "rating": 17.45},
            {
                "bests": [
                    {"id": 3, "song_name": "Test Song Alpha", "level_index": 3, "score": 1009200, "rating": 16.45},
                    {"id": 8001, "song_name": "ChuFloor", "level_index": 3, "level": "14", "score": 1007600, "rating": 16.05},
                ],
                "new_bests": [
                    {"id": 8500, "song_name": "ChuNew1", "level_index": 3, "level": "14+", "score": 1008000, "rating": 16.20},
                ],
                "selections": [
                    {"id": 8800, "song_name": "S10Star", "level_index": 3, "level": "14+", "score": 1006000, "rating": 16.00},
                ],
            },
            catalog=self.catalog,
            source_note="数据源：水鱼",
        )
        self.assertEqual(chu_card["header"]["rating_band"], "17.40-17.59")
        chu_hl = [s for s in chu_card["sections"] if s["key"] == "highlights"][0]
        self.assertTrue(any(it["badge"] == "SSS+" for it in chu_hl["items"]))
        self.assertTrue(any(it["badge"] == "SSS" for it in chu_hl["items"]))
        self.assertTrue(any("中二 鸟率 35.0%" in it["sub_info"] for it in chu_hl["items"]))
        chu_push = [s for s in chu_card["sections"] if s["key"] == "push"][0]
        self.assertTrue(any("S10候补" in it["tags"] for it in chu_push["items"]))
        self.assertTrue(any("进B30" in " ".join(it["tags"]) for it in chu_push["items"]))
        self.assertTrue(all("AJ" not in it["reason"] for it in chu_push["items"]))

    def test_mai_pool_floors_float_dx_rating_before_sum(self) -> None:
        from core.query import _mai_chart_rating, _summarize_mai_pool

        charts = [
            {"song_id": 1, "song_name": "A", "type": "dx", "level_index": 3, "achievements": 100.5, "dx_rating": 310.6656},
            {"song_id": 2, "song_name": "B", "type": "dx", "level_index": 3, "achievements": 100.5, "dx_rating": 310.6656},
            {"song_id": 3, "song_name": "C", "type": "dx", "level_index": 3, "achievements": 100.5, "level_value": 13.8},
        ]
        self.assertEqual(_mai_chart_rating(charts[0]), 310)
        self.assertEqual(_mai_chart_rating(charts[2]), 310)
        self.assertEqual(_mai_chart_rating({"dx_rating": 309.9999999999}), 309)
        _, _, total = _summarize_mai_pool("旧曲 B35", charts, {})
        self.assertEqual(total, 930)

    def test_chu_pool_and_card_avg_truncated_to_two_decimals(self) -> None:
        from core.query import _summarize_chu_pool, build_profile_card_data

        b30 = [{"id": i, "song_name": f"S{i}", "level_index": 3, "score": 1007500, "rating": 14.01 if i < 29 else 14.00} for i in range(30)]
        lines, avg_ra, _ = _summarize_chu_pool("旧曲 B30", b30, {})
        self.assertEqual(avg_ra, 14.00)
        self.assertIn("合计 420.29 | 均单曲 14.00", lines[0])

        card = build_profile_card_data("chunithm", {"name": "AvgFloor", "rating": 14.00}, {"bests": b30, "new_bests": [], "selections": []}, catalog=self.catalog)
        b30_stat = dict(card["stats"]).get("B30 旧曲均值", "")
        self.assertTrue(b30_stat.startswith("14.00 "))


if __name__ == "__main__":
    unittest.main()
