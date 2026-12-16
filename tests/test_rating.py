# -*- coding: utf-8 -*-
"""core.rating 精确 Rating 数学计算单元测试。"""

from __future__ import annotations

import unittest

from core.rating import (
    chunithm_push_candidates,
    chunithm_s10_to_b30_candidates,
    chunithm_single_rating,
    maimai_push_candidates,
    maimai_single_rating,
)


class TestRating(unittest.TestCase):
    def test_maimai_single_rating_thresholds_and_cap(self) -> None:
        # 100.5% 封顶（22.4），101.0% 与 100.5% 完全相同
        r_cap = maimai_single_rating(14.7, 100.5)
        r_over = maimai_single_rating(14.7, 101.0)
        self.assertEqual(r_cap, 330)
        self.assertEqual(r_over, r_cap)

        # 各关键分段系数
        self.assertEqual(maimai_single_rating(14.0, 100.0), 302)  # 14.0 * 1.0 * 21.6 = 302.4 -> 302
        self.assertEqual(maimai_single_rating(14.0, 99.5), 293)   # 14.0 * 0.995 * 21.1 = 293.923 -> 293
        self.assertEqual(maimai_single_rating(14.0, 99.0), 288)   # 14.0 * 0.99 * 20.8 = 288.288 -> 288
        self.assertEqual(maimai_single_rating(14.0, 98.0), 278)   # 14.0 * 0.98 * 20.3 = 278.516 -> 278
        self.assertEqual(maimai_single_rating(14.0, 97.0), 271)   # 14.0 * 0.97 * 20.0 = 271.6 -> 271
        self.assertEqual(maimai_single_rating(14.0, 94.0), 221)   # 14.0 * 0.94 * 16.8 = 221.088 -> 221
        self.assertEqual(maimai_single_rating(14.0, 90.0), 191)   # 14.0 * 0.90 * 15.2 = 191.52 -> 191
        self.assertEqual(maimai_single_rating(14.0, 80.0), 152)   # 14.0 * 0.80 * 13.6 = 152.32 -> 152
        self.assertEqual(maimai_single_rating(0.0, 100.0), 0)

        # 13.8 鸟加与临界系数精确取整校验
        self.assertEqual(maimai_single_rating(13.8, 100.5), 310)
        self.assertEqual(maimai_single_rating(13.8, 100.8540), 310)
        self.assertEqual(maimai_single_rating(13.8, 100.4999), 307)
        self.assertEqual(maimai_single_rating(13.9, 100.5), 312)
        self.assertEqual(maimai_single_rating(14.2, 100.5), 319)
        self.assertEqual(maimai_single_rating(14.0, 99.9999), 299)  # 14 * 0.999999 * 21.4 = 299.5997 -> 299
        self.assertEqual(maimai_single_rating(14.0, 98.9999), 285)  # 14 * 0.989999 * 20.6 = 285.5157 -> 285
        self.assertEqual(maimai_single_rating(14.0, 96.9999), 239)  # 14 * 0.969999 * 17.6 = 239.0077 -> 239
        self.assertEqual(maimai_single_rating(14.0, 79.9999), 143)  # 14 * 0.799999 * 12.8 = 143.3598 -> 143

    def test_chunithm_low_score_800k_breakpoint(self) -> None:
        const = 14.3
        self.assertEqual(chunithm_single_rating(const, 500000), 0.0)
        self.assertEqual(chunithm_single_rating(const, 800000), 4.65)  # (14.3 - 5) / 2 = 4.65
        self.assertEqual(chunithm_single_rating(const, 650000), 2.32)  # 4.65 * 0.5 = 2.325 -> 2.32
        self.assertEqual(chunithm_single_rating(const, 850000), 6.97)  # (4.65 + 9.30) / 2 = 6.975 -> 6.97

    def test_floor_int_strict_without_epsilon_bias(self) -> None:
        from core.rating import floor_int

        self.assertEqual(floor_int(309.9999999999), 309)
        self.assertEqual(floor_int(310.0), 310)
        self.assertEqual(floor_int("310.6656"), 310)
        self.assertEqual(floor_int("309.999999999999999999999"), 309)

    def test_maimai_push_candidates_excludes_capped(self) -> None:
        charts = [
            {"song_id": 1, "song_name": "CappedSong", "type": "dx", "level_index": 3, "level_value": 14.9, "achievements": 100.65},
            {"song_id": 2, "song_name": "NearSSSPlus", "type": "dx", "level_index": 3, "level_value": 14.6, "achievements": 100.2},
            {"song_id": 3, "song_name": "LowConst", "type": "dx", "level_index": 3, "level_value": 13.5, "achievements": 99.8},
        ]
        cands = maimai_push_candidates(charts, {}, floor_rating=290, limit=5)
        titles = [c["title"] for c in cands]
        self.assertNotIn("CappedSong", titles)
        self.assertIn("NearSSSPlus", titles)
        self.assertEqual(cands[0]["title"], "NearSSSPlus")
        self.assertEqual(cands[0]["target_achievement"], 100.5)
        expected_delta = maimai_single_rating(14.6, 100.5) - maimai_single_rating(14.6, 100.2)
        self.assertEqual(cands[0]["delta"], expected_delta)

    def test_chunithm_single_rating_breakpoints_and_cap(self) -> None:
        const = 14.3
        self.assertEqual(chunithm_single_rating(const, 1009000), 16.45)
        self.assertEqual(chunithm_single_rating(const, 1010000), 16.45)  # 封顶
        self.assertEqual(chunithm_single_rating(const, 1007500), 16.30)
        self.assertEqual(chunithm_single_rating(const, 1005000), 15.80)
        self.assertEqual(chunithm_single_rating(const, 1000000), 15.30)
        self.assertEqual(chunithm_single_rating(const, 975000), 14.30)
        self.assertEqual(chunithm_single_rating(const, 925000), 11.30)
        self.assertEqual(chunithm_single_rating(const, 900000), 9.30)
        # 线性插值 + 向下截断保留两位小数：1008250 位于 1007500(+2.00) 与 1009000(+2.15) 中点 (+2.075 -> 16.375 -> 16.37)
        self.assertEqual(chunithm_single_rating(const, 1008250), 16.37)

    def test_chunithm_push_candidates_and_s10_to_b30(self) -> None:
        charts = [
            {"id": 1, "song_name": "ChuCapped", "level_index": 3, "level_value": 15.0, "score": 1009200},
            {"id": 2, "song_name": "ChuPush", "level_index": 3, "level_value": 14.8, "score": 1006000},
        ]
        cands = chunithm_push_candidates(charts, {}, limit=5)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["title"], "ChuPush")
        self.assertEqual(cands[0]["target_score"], 1007500)
        self.assertAlmostEqual(cands[0]["total_delta"], cands[0]["delta"] / 50.0, places=6)

        s10 = [
            {"id": 10, "song_name": "S10Capped", "level_index": 3, "level_value": 15.0, "score": 1009000},
            {"id": 11, "song_name": "S10TooLow", "level_index": 3, "level_value": 13.5, "score": 1005000},  # max 15.65 <= 16.00
            {"id": 12, "song_name": "S10Potential", "level_index": 3, "level_value": 14.5, "score": 1005500},  # max 16.65 > 16.00
        ]
        s10_cands = chunithm_s10_to_b30_candidates(s10, {}, b30_floor_rating=16.00, limit=5)
        self.assertEqual([c["title"] for c in s10_cands], ["S10Potential"])
        self.assertAlmostEqual(s10_cands[0]["sss_gain"], 0.50, places=2)
        self.assertAlmostEqual(s10_cands[0]["sss_total_delta"], 0.01, places=4)
        self.assertAlmostEqual(s10_cands[0]["sss_plus_gain"], 0.65, places=2)
        self.assertAlmostEqual(s10_cands[0]["sss_plus_total_delta"], 0.013, places=4)


if __name__ == "__main__":
    unittest.main()
