# -*- coding: utf-8 -*-
"""core.render Markdown 锐评卡片渲染单元测试。"""

from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from core.render import (
    _CHUNI_DIFF_THEMES,
    _DIFF_THEMES,
    _FULL_PAD,
    _FULL_WIDTH,
    _RISO_INK,
    _RISO_PAPER,
    _chuni_diff_pill_color,
    _chuni_diff_theme,
    _clean_review_title,
    _compact_source_note,
    _diff_theme,
    _get_font,
    _inline_runs,
    _text_width,
    _truncate_text,
    render_chuni_rank_card,
    render_review_card,
)


class TestRender(unittest.TestCase):
    def test_render_markdown_review_card_png(self) -> None:
        md = """
# 总体锐评
你的 **旧曲 B35** 已经相当扎实，但 **新曲 B15** 还有很大提升空间。

## 推分建议
- `PANDORA PARADOXXX` [MAS 14.7]：目前 100.2000%，推到 `100.5%` 预计 **+8** Rating
- 严禁盲目刷 AP 涨分，100.5000% 即封顶

---

### 总结
> 稳住底力，优先补齐新曲池高性价比定数！
1. 先打 14.0+ 新曲鸟加
2. 再补旧曲地板
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = render_review_card(
                title="舞萌 B50 锐评报告",
                markdown_body=md,
                game="maimai",
                out_dir=Path(tmpdir),
            )
            self.assertTrue(out_path.exists())
            raw = out_path.read_bytes()
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
            with Image.open(out_path) as img:
                w, h = img.size
                self.assertEqual(w, 900)
                self.assertGreaterEqual(h, 300)
                self.assertLessEqual(h, 4800)

    def test_render_extreme_long_text_capped(self) -> None:
        long_md = "\n".join(f"- 第 {i} 首推荐曲目 **TestSong{i}** 预计 +0.02" for i in range(400))
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = render_review_card(
                title="超长测试",
                markdown_body=long_md,
                game="chunithm",
                out_dir=Path(tmpdir),
            )
            self.assertTrue(out_path.exists())
            with Image.open(out_path) as img:
                w, h = img.size
                self.assertEqual(w, 900)
                self.assertLessEqual(h, 4800)

    def test_inline_runs_note_red_and_png(self) -> None:
        runs = _inline_runs("推荐推 ==PANDORA PARADOXXX==，预计 <r>+8 Rating</r>，注意 **100.5%** 与 `MAS 14.7`")
        self.assertEqual(
            runs,
            [
                ("推荐推 ", "plain"),
                ("PANDORA PARADOXXX", "note"),
                ("，预计 ", "plain"),
                ("+8 Rating", "note"),
                ("，注意 ", "plain"),
                ("100.5%", "bold"),
                (" 与 ", "plain"),
                ("MAS 14.7", "code"),
            ],
        )

        md = """
## ==重点推分== 建议
- 直接点名 ==PANDORA PARADOXXX== [MAS 14.7]：冲到 <r>100.5000%</r> 立刻拿满
> 引用里也能用 ==批注红重点== 和 <r>双语法</r>
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = render_review_card(
                title="批注红测试",
                markdown_body=md,
                game="maimai",
                out_dir=Path(tmpdir),
            )
            self.assertTrue(out_path.exists())
            self.assertTrue(out_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_render_full_analysis_card_with_jackets_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            jacket_834 = tmp / "834.png"
            Image.new("RGB", (128, 128), (90, 170, 240)).save(jacket_834, format="PNG")

            card_data = {
                "game": "maimai",
                "header": {
                    "nickname": "NaixiTester",
                    "rating_str": "15230",
                    "rating_band": "15200-15399",
                    "old_new_str": "B35 10680 / B15 4550",
                    "source_note": "数据源：落雪（双源择优）",
                },
                "stats": [
                    ("总达成率均值", "100.38%"),
                    ("B35 旧曲均值", "100.52% / 305.1"),
                    ("B15 新曲均值", "100.05% / 303.3"),
                    ("平均定数", "14.22"),
                    ("已封顶 (鸟加)", "18 / 50 首"),
                ],
                "sections": [
                    {
                        "key": "highlights",
                        "title": "亮点谱面",
                        "theme": "green",
                        "items": [
                            {
                                "song_id": 834,
                                "raw_song_id": 834,
                                "title": "PANDORA PARADOXXX",
                                "diff_label": "Master 14.7",
                                "score_str": "100.8123%",
                                "ra_str": "RA: 329",
                                "badge": "SSS+",
                                "sub_info": "全服均值 99.10% | 拟合定数 15.05",
                                "tags": ["旧曲 B35", "硬核亮点", "已封顶"],
                                "reason": "",
                            },
                            {
                                "song_id": 9999,
                                "raw_song_id": 19999,
                                "title": "MissingJacketSong",
                                "diff_label": "Re:MASTER 14.5",
                                "score_str": "100.5500%",
                                "ra_str": "RA: 324",
                                "badge": "SSS+",
                                "sub_info": "DX 谱面 | 定数 14.5",
                                "tags": ["新曲 B15", "已封顶"],
                                "reason": "",
                            },
                        ],
                    },
                    {
                        "key": "lowlights",
                        "title": "短板 / 地板",
                        "theme": "pink",
                        "items": [
                            {
                                "song_id": 834,
                                "raw_song_id": 834,
                                "title": "FloorSong",
                                "diff_label": "Master 13.9",
                                "score_str": "99.8500%",
                                "ra_str": "RA: 288",
                                "badge": "SS+",
                                "sub_info": "STD 谱面 | 定数 13.9",
                                "tags": ["旧曲 B35", "池内地板"],
                                "reason": "",
                            }
                        ],
                    },
                    {
                        "key": "top_ra",
                        "title": "单曲 RA 最高",
                        "theme": "yellow",
                        "items": [
                            {
                                "song_id": 834,
                                "raw_song_id": 834,
                                "title": "PANDORA PARADOXXX",
                                "diff_label": "Master 14.7",
                                "score_str": "100.8123%",
                                "ra_str": "RA: 329",
                                "badge": "SSS+",
                                "sub_info": "全服均值 99.10% | 拟合定数 15.05",
                                "tags": ["旧曲 B35", "最高 RA"],
                                "reason": "",
                            }
                        ],
                    },
                    {
                        "key": "push",
                        "title": "推分推荐",
                        "theme": "orange",
                        "items": [
                            {
                                "song_id": 834,
                                "raw_song_id": 834,
                                "title": "PushTarget",
                                "diff_label": "Master 14.3",
                                "score_str": "100.2500%",
                                "ra_str": "RA: 308",
                                "badge": "SSS",
                                "sub_info": "全服均值 99.80% | 拟合定数 14.40",
                                "tags": ["新曲 B15", "鸟加 +12"],
                                "reason": "差 0.25% 到 100.5%，净赚 +12 RA",
                            }
                        ],
                    },
                ],
            }
            md = """
## B50 总体诊断
- 你的 ==PANDORA PARADOXXX== [MAS 14.7] 硬核含金量拉满，**旧曲底力很稳**。
- 新曲池把 ==PushTarget== 推到 <r>100.5000%</r> 就能直接 +12 Rating！
"""
            out_path = render_review_card(
                title="舞萌 B50 锐评报告",
                markdown_body=md,
                game="maimai",
                out_dir=tmp,
                card_data=card_data,
                summary="旧曲底力扎实，新曲补齐两首 14.3 鸟加稳进 15300！",
                jacket_map={834: jacket_834},
            )
            self.assertTrue(out_path.exists())
            self.assertTrue(out_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            with Image.open(out_path) as img:
                w, h = img.size
                self.assertEqual(w, 1080)
                self.assertGreaterEqual(h, 600)
                self.assertLessEqual(h, 5400)
                # 验证模板 3（Risograph）米白纸底色特征
                px = img.getpixel((w // 2, 10))
                self.assertTrue(all(abs(px[i] - _RISO_PAPER[i]) <= 8 for i in range(3)))

    def test_compact_source_note_and_clean_review_title(self) -> None:
        self.assertEqual(
            _compact_source_note("数据源：落雪（双源择优：落雪 16076 vs 水鱼 16050）"),
            "数据源: 落雪 (16076 > 水鱼 16050)",
        )
        self.assertEqual(
            _compact_source_note("数据源：水鱼（双源择优：落雪 16.40 vs 水鱼 16.55）"),
            "数据源: 水鱼 (16.55 > 落雪 16.40)",
        )
        self.assertEqual(_compact_source_note("数据源：落雪"), "数据源: 落雪")
        self.assertEqual(_clean_review_title("", "maimai"), "舞萌 DX B50 锐评")
        self.assertEqual(_clean_review_title("", "chunithm"), "中二节奏 B30+N20 锐评")
        self.assertEqual(
            _clean_review_title("舞萌 DX B50 锐评 · NaixiTester", "maimai", "NaixiTester"),
            "舞萌 DX B50 锐评",
        )

    def test_review_pill_no_false_ellipsis(self) -> None:
        f_rev_pill = _get_font(22, bold=True)
        inner = _FULL_WIDTH - _FULL_PAD * 2
        for title in ("中二节奏 B30+N20 锐评", "舞萌 DX B50 锐评"):
            rp_txt_w = _text_width(f_rev_pill, title)
            rp_pill_w = min(inner - 40, math.ceil(rp_txt_w) + 40)
            self.assertLessEqual(rp_txt_w, rp_pill_w - 32)
            drawn = (
                _truncate_text(title, f_rev_pill, rp_pill_w - 32)
                if rp_txt_w > rp_pill_w - 32
                else title
            )
            self.assertEqual(drawn, title)
            self.assertNotIn("…", drawn)

    def test_render_chuni_rank_card_risograph(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            jacket = tmp / "1001.png"
            Image.new("RGB", (128, 128), (255, 72, 176)).save(jacket, format="PNG")

            for order, metric in (("desc", "sss_plus"), ("asc", "sss")):
                rank_data = {
                    "constant_label": "14.5–14.9",
                    "metric": metric,
                    "metric_label": "鸟加率" if metric == "sss_plus" else "鸟率",
                    "order": order,
                    "order_label": "从高到低 · 雅迪向" if order == "desc" else "从低到高 · 诈称向",
                    "difficulty": "",
                    "total_count": 42,
                    "shown_count": 2,
                    "top_rate": 48.20,
                    "median_rate": 24.50,
                    "items": [
                        {
                            "rank": 1,
                            "song_id": 1001,
                            "title": "Sample Yadi Song",
                            "artist": "ComposerA",
                            "bpm": 185,
                            "diff": "MAS",
                            "ds": 14.7,
                            "combo": 1350,
                            "players": 6500,
                            "sss_plus_rate": 48.20,
                            "sss_rate": 75.30,
                            "aj_rate": 9.4,
                            "fc_rate": 22.1,
                            "verdict": "雅迪",
                        },
                        {
                            "rank": 2,
                            "song_id": 9999,
                            "title": "Sample Zhacheng Song",
                            "artist": "ComposerB",
                            "bpm": 210,
                            "diff": "ULT",
                            "ds": 14.9,
                            "combo": 1720,
                            "players": 3100,
                            "sss_plus_rate": 11.40,
                            "sss_rate": 36.80,
                            "aj_rate": 0.9,
                            "fc_rate": 3.8,
                            "verdict": "诈称",
                        },
                    ],
                }
                out_path = render_chuni_rank_card(rank_data, out_dir=tmp, jacket_map={1001: jacket})
                self.assertTrue(out_path.exists())
                self.assertTrue(out_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
                with Image.open(out_path) as img:
                    w, h = img.size
                    self.assertEqual(w, 1080)
                    self.assertGreaterEqual(h, 440)
                    self.assertLessEqual(h, 5400)
                    px = img.getpixel((w // 2, 10))
                    self.assertTrue(all(abs(px[i] - _RISO_PAPER[i]) <= 8 for i in range(3)))

    def test_chuni_diff_themes_and_rank_card_colors(self) -> None:
        aliases = [
            ("REM", "REM"),
            ("Re:MASTER", "REM"),
            ("Re:Master", "REM"),
            ("ReMASTER", "REM"),
            ("Re:MASTER 14.7", "REM"),
            ("ULT", "ULT"),
            ("ULTIMA", "ULT"),
            ("ultima", "ULT"),
            ("ULT 14.8", "ULT"),
            ("MAS", "MAS"),
            ("MASTER", "MAS"),
            ("Master 14.5", "MAS"),
            ("EXP", "EXP"),
            ("EXPERT", "EXP"),
            ("Expert 13.5", "EXP"),
            ("ADV", "ADV"),
            ("ADVANCED", "ADV"),
            ("BAS", "BAS"),
            ("BASIC", "BAS"),
            ("UNKNOWN", "MAS"),
            ("", "MAS"),
        ]
        for raw, expected in aliases:
            theme = _diff_theme(raw)
            self.assertEqual(theme, _DIFF_THEMES[expected])
            self.assertEqual(_chuni_diff_theme(raw), _CHUNI_DIFF_THEMES[expected])
            self.assertEqual(_chuni_diff_pill_color(raw), _DIFF_THEMES[expected]["pill"])

        self.assertEqual(_diff_theme("REM")["pill_text"], (98, 66, 146))
        self.assertEqual(_diff_theme("ADV")["pill_text"], _RISO_INK)
        for key in ("ULT", "MAS", "EXP", "BAS"):
            self.assertEqual(_diff_theme(key)["pill_text"], (255, 255, 255))

        diffs = ["REM", "ULT", "MAS", "EXP", "ADV", "BAS"]
        items = [
            {
                "rank": i + 1,
                "song_id": 2000 + i,
                "title": f"Song {d}",
                "artist": "Tester",
                "bpm": 180,
                "diff": d,
                "ds": 13.0 + i * 0.4,
                "combo": 1000 + i * 100,
                "players": 5000,
                "sss_plus_rate": 30.0 - i,
                "sss_rate": 60.0 - i,
                "aj_rate": 5.0,
                "fc_rate": 15.0,
                "verdict": "雅迪" if i % 2 == 0 else "诈称",
            }
            for i, d in enumerate(diffs)
        ]
        rank_data = {
            "constant_label": "13.0–15.0",
            "metric": "sss_plus",
            "metric_label": "鸟加率",
            "order": "desc",
            "order_label": "从高到低 · 雅迪向",
            "difficulty": "",
            "total_count": 6,
            "shown_count": 6,
            "top_rate": 30.0,
            "median_rate": 28.0,
            "items": items,
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = render_chuni_rank_card(rank_data, out_dir=Path(tmpdir))
            self.assertTrue(out_path.exists())
            with Image.open(out_path) as img:
                col_gap = 14
                col_w = (_FULL_WIDTH - _FULL_PAD * 2 - col_gap) // 2
                cards_start_y = _FULL_PAD + 204 + 22
                card_h = 144
                row_gap = 12
                for idx, d in enumerate(diffs):
                    cx = _FULL_PAD + (idx % 2) * (col_w + col_gap)
                    cy = cards_start_y + (idx // 2) * (card_h + row_gap)
                    px = img.getpixel((cx + 50, cy + 132))
                    self.assertEqual(px[:3], _DIFF_THEMES[d]["bg"])

    def test_full_analysis_card_six_diff_colors(self) -> None:
        diff_specs = [
            ("Re:MASTER 14.7", "REM"),
            ("ULT 14.8", "ULT"),
            ("Master 14.5", "MAS"),
            ("Expert 13.5", "EXP"),
            ("Advanced 11.2", "ADV"),
            ("Basic 7.0", "BAS"),
        ]
        card_data = {
            "game": "maimai",
            "header": {
                "nickname": "DiffTester",
                "rating_str": "15000",
                "rating_band": "15000-15199",
                "old_new_str": "B35 10500 / B15 4500",
                "source_note": "数据源：落雪",
            },
            "stats": [("总达成率均值", "100.30%")],
            "sections": [
                {
                    "key": "highlights",
                    "title": "亮点谱面",
                    "theme": "green",
                    "items": [
                        {
                            "song_id": 3000 + i,
                            "raw_song_id": 3000 + i,
                            "title": f"DiffSong {key}",
                            "diff_label": label,
                            "score_str": "100.6000%",
                            "ra_str": "RA: 320",
                            "badge": "SSS+",
                            "sub_info": "测试信息",
                            "tags": ["旧曲 B35"],
                            "reason": "",
                        }
                        for i, (label, key) in enumerate(diff_specs)
                    ],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = render_review_card(
                title="难度底板测试",
                markdown_body="## 测试\n- 6 难度底板",
                game="maimai",
                out_dir=Path(tmpdir),
                card_data=card_data,
            )
            self.assertTrue(out_path.exists())
            with Image.open(out_path) as img:
                col_gap = 14
                col_w = (_FULL_WIDTH - _FULL_PAD * 2 - col_gap) // 2
                cards_start_y = _FULL_PAD + 192 + 22 + 42
                card_h = 136
                row_gap = 12
                for idx, (_, expected_key) in enumerate(diff_specs):
                    cx = _FULL_PAD + (idx % 2) * (col_w + col_gap)
                    cy = cards_start_y + (idx // 2) * (card_h + row_gap)
                    px = img.getpixel((cx + 50, cy + 124))
                    self.assertEqual(px[:3], _DIFF_THEMES[expected_key]["bg"])


if __name__ == "__main__":
    unittest.main()
