# -*- coding: utf-8 -*-
"""core.roast_llm 独立旁路 Sunny 锐评引擎与防误触守卫单元测试。"""

from __future__ import annotations

import re
import unittest
from types import SimpleNamespace

from core.roast_llm import (
    _FORBIDDEN_OUTPUT_PATTERNS,
    _SUNNY_PRAISE_MARKERS,
    _SUNNY_SHOW_MARKERS,
    _SUNNY_SPOKEN_MARKERS,
    _SUNNY_STYLE_MARKERS,
    build_sunny_system_prompt,
    clean_forbidden_patterns,
    fallback_roast,
    generate_sunny_roast,
    parse_roast_json,
)

# 与 main.py 中的防误触守卫正则保持一致
_GUARD_RE = re.compile(
    r"(舞萌|maimai|mai\b|中二|chuni|chunithm|b50|b30|n20|s10|rating|查分|推分|落雪|水鱼|鸟加|定数|底力)",
    re.IGNORECASE,
)


class _FakeProvider:
    def __init__(self, reply: str = "", exc: Exception | None = None) -> None:
        self.reply = reply
        self.exc = exc
        self.calls: list[tuple[str, str]] = []

    async def text_chat(
        self, prompt: str, contexts: list | None = None, system_prompt: str = ""
    ) -> SimpleNamespace:
        self.calls.append((prompt, system_prompt))
        if self.exc is not None:
            raise self.exc
        return SimpleNamespace(completion_text=self.reply)


class _FakeContext:
    def __init__(self, by_id: dict[str, _FakeProvider] | None = None, using: _FakeProvider | None = None) -> None:
        self._by_id = by_id or {}
        self._using = using

    def get_provider_by_id(self, pid: str):
        return self._by_id.get(pid)

    def get_using_provider(self):
        return self._using


class TestRoastLlm(unittest.IsolatedAsyncioTestCase):
    def test_sunny_markers_and_prompt_rules(self) -> None:
        self.assertNotIn("OneCat", _SUNNY_STYLE_MARKERS)
        self.assertTrue(len(_SUNNY_PRAISE_MARKERS) >= 10)
        self.assertTrue(len(_SUNNY_SPOKEN_MARKERS) >= 6)
        self.assertTrue(len(_SUNNY_SHOW_MARKERS) >= 8)
        self.assertIn("综上所述", _FORBIDDEN_OUTPUT_PATTERNS)

        mai_prompt = build_sunny_system_prompt("maimai")
        self.assertIn("100.5000%", mai_prompt)
        self.assertIn("==关键词==", mai_prompt)
        self.assertIn("舞萌 DX B50 锐评", mai_prompt)
        self.assertIn("严禁带「万」", mai_prompt)
        self.assertIn("逆诈称叫「雅迪」", mai_prompt)
        self.assertNotIn("OneCat", mai_prompt)

        chu_prompt = build_sunny_system_prompt("chunithm")
        self.assertIn("1,009,000", chu_prompt)
        self.assertIn("S10", chu_prompt)
        self.assertIn("中二节奏 B30+N20 锐评", chu_prompt)
        self.assertIn("10085", chu_prompt)
        self.assertIn("严禁说「100.8万」", chu_prompt)

    def test_parse_roast_json_fence_and_cleaning(self) -> None:
        raw = """```json
{
  "title": "舞萌 DX B50 锐评 · 某玩家",
  "roast": "综上所述，家人们往下一滑看到 ==PANDORA PARADOXXX== 直接傻了，没有AP也没事，这底力固若金汤，w5 阶段别硬刷了！",
  "summary": "综上所述：底力固若金汤，去推 ==14.3== 未封顶曲！"
}
```"""
        parsed = parse_roast_json(raw, "舞萌 DX B50 锐评")
        self.assertEqual(parsed["title"], "舞萌 DX B50 锐评")
        self.assertNotIn("综上所述", parsed["roast"])
        self.assertNotIn("w5", parsed["roast"])
        self.assertNotIn("没有AP", parsed["roast"])
        self.assertIn("==PANDORA PARADOXXX==", parsed["roast"])
        self.assertLessEqual(len(parsed["summary"]), 80)

        # 非 JSON 纯文本优雅回退
        plain = "家人们，这盘面固若金汤，==系ぎて== 直接封神！"
        fb = parse_roast_json(plain, "舞萌 DX B50 锐评")
        self.assertEqual(fb["title"], "舞萌 DX B50 锐评")
        self.assertIn("==系ぎて==", fb["roast"])
        self.assertTrue(len(fb["summary"]) > 0)

        self.assertEqual(clean_forbidden_patterns("首先，整体来看，w6高 很有实力。"), "很有实力。")

    def test_fallback_roast_contains_song_and_highlights(self) -> None:
        card_data = {
            "header": {
                "rating_str": "15230",
                "rating_band": "15200-15399",
                "old_new_str": "B35 10680 / B15 4550",
            },
            "sections": [
                {"key": "highlights", "items": [{"title": "PANDORA PARADOXXX", "score_str": "100.8123%"}]},
                {"key": "lowlights", "items": [{"title": "FloorSong", "score_str": "99.8500%"}]},
                {"key": "push", "items": [{"title": "PushTarget", "reason": "差 0.25% 到 100.5%，净赚 +12 RA"}]},
            ],
        }
        res = fallback_roast("maimai", "summary", card_data)
        self.assertEqual(res["title"], "舞萌 DX B50 锐评")
        self.assertIn("==PANDORA PARADOXXX==", res["roast"])
        self.assertIn("==100.8123==", res["roast"])
        self.assertIn("==PushTarget==", res["roast"])
        self.assertIn("==100.5==（鸟加）", res["roast"])
        self.assertNotIn("万", res["roast"])
        self.assertLessEqual(len(res["summary"]), 80)

        chu_card = {
            "header": {
                "rating_str": "16.45",
                "rating_band": "16.40-16.59",
                "old_new_str": "B30 16.50 / N20 16.38",
            },
            "sections": [
                {"key": "highlights", "items": [{"title": "ChuTop", "score_str": "1,008,500"}]},
                {"key": "lowlights", "items": [{"title": "ChuLow", "score_str": "1,007,000"}]},
                {"key": "push", "items": [{"title": "ChuPush", "reason": "差 500 分到 1,009,000，总分 +0.020（鸟加 满潜 +0.020）"}]},
            ],
        }
        chu_res = fallback_roast("chunithm", "summary", chu_card)
        self.assertIn("==10085==", chu_res["roast"])
        self.assertIn("==1007==", chu_res["roast"])
        self.assertIn("==1009==（鸟加）", chu_res["roast"])
        self.assertNotIn("万", chu_res["roast"])

    def test_summary_not_truncated_within_limit(self) -> None:
        long_summary = "纯靠B30地板硬撑场面，清完新曲池那几首14.2未封顶就能直接起飞上分，冲刺下一分段！"
        self.assertTrue(40 <= len(long_summary) <= 60)
        raw = f'{{"title": "舞萌 DX B50 锐评", "roast": "家人们，==PANDORA== 固若金汤！", "summary": "{long_summary}"}}'
        parsed = parse_roast_json(raw, "舞萌 DX B50 锐评")
        self.assertEqual(parsed["summary"], long_summary)
        self.assertNotIn("…", parsed["summary"])

        # 超过 80 字时优先按句末标点截断
        over_summary = "纯靠B30地板硬撑场面，清完新曲池那几首14.2未封顶就能直接起飞上分，冲刺下一分段！后面这半句是多余的补充说明用来撑破八十字上限以验证句末截断逻辑是否生效并且不会留下多余的省略号。"
        raw_over = f'{{"title": "舞萌 DX B50 锐评", "roast": "家人们，==PANDORA== 固若金汤！", "summary": "{over_summary}"}}'
        parsed_over = parse_roast_json(raw_over, "舞萌 DX B50 锐评")
        self.assertEqual(parsed_over["summary"], long_summary)
        self.assertNotIn("…", parsed_over["summary"])

        # 纯文本回退提取 summary 时，35-55 字完整句不被截断成省略号
        plain_roast = "家人们，这盘面纯靠B30硬撑着，把新曲池几首未封顶清完直接起飞！后面还有更多分析。"
        fb = parse_roast_json(plain_roast, "舞萌 DX B50 锐评")
        self.assertEqual(fb["summary"], "家人们，这盘面纯靠B30硬撑着，把新曲池几首未封顶清完直接起飞！")
        self.assertNotIn("…", fb["summary"])

    async def test_generate_sunny_roast_provider_selection_and_fallback(self) -> None:
        p_custom = _FakeProvider('{"title": "忽略", "roast": "家人们，==系ぎて== 固若金汤！", "summary": "底力扎实"}')
        p_default = _FakeProvider('{"title": "忽略", "roast": "默认模型：==PANDORA== 封神！", "summary": "默认总结"}')
        ctx = _FakeContext(by_id={"custom_id": p_custom}, using=p_default)

        res1 = await generate_sunny_roast(ctx, "custom_id", "maimai", "B50数据", None)
        self.assertEqual(len(p_custom.calls), 1)
        self.assertEqual(len(p_default.calls), 0)
        self.assertIn("==系ぎて==", res1["roast"])

        # provider_id 为空时回退到默认主模型
        res2 = await generate_sunny_roast(ctx, "", "maimai", "B50数据", None)
        self.assertEqual(len(p_default.calls), 1)
        self.assertIn("==PANDORA==", res2["roast"])

        # 模型异常时优雅保底
        p_err = _FakeProvider(exc=RuntimeError("boom"))
        ctx_err = _FakeContext(by_id={"err": p_err})
        res3 = await generate_sunny_roast(ctx_err, "err", "chunithm", "B30+N20数据", None)
        self.assertEqual(res3["title"], "中二节奏 B30+N20 锐评")
        self.assertIn("==1009==（鸟加）", res3["roast"])

        # completion_text 为空时触发 fallback_roast，绝不泄露 SimpleNamespace repr
        p_empty = _FakeProvider("")
        ctx_empty = _FakeContext(by_id={"empty": p_empty})
        res4 = await generate_sunny_roast(ctx_empty, "empty", "maimai", "B50数据", None)
        self.assertEqual(res4["title"], "舞萌 DX B50 锐评")
        self.assertNotIn("SimpleNamespace", res4["roast"])
        self.assertNotIn("completion_text", res4["roast"])
        self.assertIn("==100.5==（鸟加）", res4["roast"])

    def test_anti_misfire_guard_regex(self) -> None:
        # 日常锐评群友/锐评自己，未提音游词 -> 必须拦截
        self.assertIsNone(_GUARD_RE.search("锐评一下群友小王"))
        self.assertIsNone(_GUARD_RE.search("奶汐锐评一下我"))
        self.assertIsNone(_GUARD_RE.search("帮我看看这个人的发言怎么样"))
        # 明确提到音游词 -> 放行
        self.assertIsNotNone(_GUARD_RE.search("帮我锐评一下舞萌 B50"))
        self.assertIsNotNone(_GUARD_RE.search("看看我的 chunithm rating"))
        self.assertIsNotNone(_GUARD_RE.search("查分 B30 N20 S10"))


if __name__ == "__main__":
    unittest.main()
