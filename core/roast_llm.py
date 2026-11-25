# -*- coding: utf-8 -*-
"""独立旁路 Sunny 风格音游 B50/B30+N20 锐评生成引擎。"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

try:
    from astrbot.api import logger
except ImportError:  # pragma: no cover - 本地单测环境兜底
    logger = logging.getLogger("chumai_stats")

# ── Sunny 口播风格词库常量（与主对话人设解耦，专注纯正音游口播） ─────────
_FORBIDDEN_OUTPUT_PATTERNS: list[str] = [
    "综上所述",
    "整体来看",
    "值得称赞",
    "值得一提",
    "由此可见",
    "不难看出",
    "毋庸置疑",
    "首先",
    "其次",
    "与其说",
    "不如说",
    "w5低",
    "w5中",
    "w5高",
    "w6低",
    "w6中",
    "w6高",
    "w5",
    "w6",
    "15k",
    "16k",
    "AP数量",
    "AP 数量",
    "AP总数",
    "AP 总数",
    "FC数量",
    "FC 数量",
    "FC总数",
    "FC 总数",
    "没有 AP",
    "没 AP",
    "0 AP",
    "AP 挂零",
    "没有AP",
    "没AP",
]

_SUNNY_STYLE_MARKERS: list[str] = [
    "家人们",
    "你告诉我",
    "有没有可能",
    "就你看",
    "那我只能说",
    "某种程度上",
    "虚低",
    "割裂",
    "榜样",
    "开香槟",
    "通透",
    "伟大",
    "变态",
    "疯了",
    "固若金汤",
    "瞻仰",
    "重量级",
    "我人直接傻",
    "是真看不懂",
    "咱就说",
    "一点毛病没有",
    "保守",
    "吃透",
    "匹配不到一块",
    "营养美味",
    "众生百态",
    "直接给你封",
    "重点表扬",
]

_SUNNY_PRAISE_MARKERS: list[str] = [
    "伟大",
    "变态",
    "疯了",
    "榜样",
    "开香槟",
    "固若金汤",
    "重量级",
    "瞻仰",
    "通透",
    "吃透",
    "行业标杆",
    "淋漓尽致",
    "我人直接傻",
    "是真看不懂",
]

_SUNNY_SPOKEN_MARKERS: list[str] = [
    "你告诉我",
    "有没有可能",
    "那我只能说",
    "就你看",
    "咱就说",
    "嘶",
    "哎",
    "对吧",
    "是吧",
]

_SUNNY_SHOW_MARKERS: list[str] = [
    "家人们",
    "瞻仰",
    "我人直接傻",
    "是真看不懂",
    "开香槟",
    "重量级",
    "往下一滑",
    "结果你这一看",
    "这就有味",
    "直接给你封",
    "重点表扬",
]

_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)
_JSON_OBJ_RE = re.compile(r"\{[\s\S]*\}")


def default_roast_title(game: str) -> str:
    """返回固定不带玩家 ID 的锐评标题。"""
    g = str(game or "maimai").strip().lower()
    if g in ("chunithm", "chu", "chuni", "中二", "中二节奏"):
        return "中二节奏 B30+N20 锐评"
    return "舞萌 DX B50 锐评"


def build_sunny_system_prompt(game: str) -> str:
    """构建 Sunny 视频口播风格的独立锐评 System Prompt。"""
    is_chuni = str(game or "maimai").strip().lower() in ("chunithm", "chu", "chuni", "中二", "中二节奏")
    fixed_title = default_roast_title(game)

    if is_chuni:
        game_name = "中二节奏 (CHUNITHM) B30+N20"
        cap_rule = (
            "1. 封顶铁律：中二节奏单曲 Rating 在 1,009,000（鸟加）即满 RA 封顶，AJ 不额外增加 Rating。"
            "严禁对标有 `[已满RA封顶]` 的曲目说“没咬住”“可惜”“差一点”，也严禁建议靠刷 AJ/AP 涨分！"
            "必须单独点评 S10 候补池里最值得顶进 B30 的高性价比曲目，不要把 S10 混进 N20。"
        )
    else:
        game_name = "舞萌 DX (maimai) B50"
        cap_rule = (
            "1. 封顶铁律：舞萌 DX 单曲 Rating 在 100.5000%（鸟加）即满 RA 封顶，AP 不额外增加 Rating。"
            "严禁对标有 `[已满RA封顶]` 的曲目说“没咬住”“可惜”“差一点”，也严禁建议靠刷 AP 涨分！"
        )

    slang_rule = (
        "2. 口语分数与术语铁律：\n"
        "   - 中二节奏 (CHUNITHM) 口语分数省略后两位或后三位，例如 1,007,000 叫 1007、1,008,500 叫 10085、1,009,000 叫 1009（或「鸟加」），严禁说「100.8万」「100.5万」；\n"
        "   - 舞萌 DX (maimai) 口语分数直接说达成率数字，例如 99.5、100.45、100.5（或「鸟加」），严禁带「万」；\n"
        "   - 术语统一：逆诈称叫「雅迪」，SSS+ 叫「鸟加」，SSS 叫「鸟」。"
    )

    praise_sample = "、".join(_SUNNY_PRAISE_MARKERS[:8])
    spoken_sample = "、".join(_SUNNY_SPOKEN_MARKERS[:6])
    show_sample = "、".join(_SUNNY_SHOW_MARKERS[:7])
    forbidden_sample = "、".join(_FORBIDDEN_OUTPUT_PATTERNS[:16])

    return (
        f"你是资深音游主播兼谱面分析师，正在录制一期纯正的 {game_name} 视频口播锐评。\n"
        "【核心任务】\n"
        "- 不写分析报告，不要分点列提纲，不要换行，不要自我介绍、模型声明或免责声明。\n"
        "- 输出一整段高密度中文口播锐评（严格控制 450–700 字）：\n"
        "  先下爆点裁决（抓最割裂/最硬核/最离谱的反差）→ 拆旧曲/新曲证据（必须点名 3–5 首真实曲名与具体成绩）→ 落到具体未封顶推分路线。\n"
        "【口播硬指标】\n"
        f"- 必须包含至少 1 个强夸赞词（如：{praise_sample}），且夸赞必须绑定具体数据（地板稳、某定数吃透、同段差距溢出等）；\n"
        f"- 必须包含至少 1 个反问式口播句（如：{spoken_sample}）；\n"
        f"- 必须包含至少 1 个节目效果转场（如：{show_sample}）；\n"
        "- 必须按 200 分细分段评价（如 15200-15399，16500+ 显著抬高尺度），禁止粗略分段黑话。\n"
        "【红线与禁区】\n"
        f"{cap_rule}\n"
        f"{slang_rule}\n"
        f"- 严禁使用任何报告腔或黑话缩写：{forbidden_sample} 等（以及 AP数量/FC总数/没有AP 这类统计腔）。\n"
        "- 禁止直接吐英文原字段名，仅可保留 ARPI/rating/B35/B15/B30/N20/S10/FC/AP。\n"
        "- 标红语法：用 `==关键词==` 标红 8–12 个核心曲名、定数与推分数字（例如 `==PANDORA PARADOXXX==`、`==14.7==`、`==100.5==`、`==+12==`）。\n"
        "【输出格式】\n"
        f'只输出严格单行 JSON，不要任何 Markdown 代码块以外的多余解释：\n'
        f'{{"title": "{fixed_title}", "roast": "一整段450-700字口播锐评（含==关键词==标红，无换行）", "summary": "≤45字完整一句话神总结（不要写一半、不要带省略号）"}}\n'
        "注意：title 严禁带玩家昵称或 ID！"
    )


def clean_forbidden_patterns(text: str) -> str:
    """清洗报告腔与黑话缩写。"""
    if not text:
        return ""
    cleaned = str(text)
    for pat in sorted(_FORBIDDEN_OUTPUT_PATTERNS, key=len, reverse=True):
        if pat in cleaned:
            cleaned = cleaned.replace(pat, "")
    cleaned = re.sub(r"[，,]{2,}", "，", cleaned)
    cleaned = re.sub(r"[。]{2,}", "。", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip(" ，,、")


def _cap_summary(summary: str, limit: int = 80) -> str:
    """限制总结最大长度：超长时优先按句末标点截断，实在没有才加省略号。"""
    s = str(summary or "").strip()
    if len(s) <= limit:
        return s
    best_idx = -1
    for sep in ("。", "！", "？", "!", "?"):
        idx = s.rfind(sep, 0, limit)
        if idx >= 8 and idx > best_idx:
            best_idx = idx
    if best_idx >= 8:
        return s[: best_idx + 1]
    return s[: limit - 1].rstrip("，,、 ") + "…"


def _extract_summary_from_roast(roast: str) -> str:
    plain = re.sub(r"==(.+?)==", r"\1", roast or "")
    plain = re.sub(r"<r>(.+?)</r>", r"\1", plain).strip()
    if not plain:
        return "底力在线，补齐未封顶短板就能稳步涨分！"
    best_idx = -1
    for sep in ("。", "！", "？", "!", "?"):
        idx = plain.find(sep)
        if 8 <= idx <= 60 and (best_idx < 0 or idx < best_idx):
            best_idx = idx
    if best_idx >= 8:
        return plain[: best_idx + 1]
    return _cap_summary(plain, 80)


def parse_roast_json(raw_text: str, default_title: str) -> dict[str, str]:
    """解析旁路模型返回的锐评 JSON，支持剥离围栏、清洗禁用词与优雅回退。"""
    text = str(raw_text or "").strip()
    if not text:
        return {"title": default_title, "roast": "", "summary": ""}

    # 剥离 ```json ... ``` 围栏
    stripped = _CODE_FENCE_RE.sub("", text).strip()

    data: dict[str, Any] | None = None
    candidates = [stripped]
    match = _JSON_OBJ_RE.search(stripped)
    if match:
        candidates.append(match.group(0))

    for cand in candidates:
        try:
            parsed = json.loads(cand, strict=False)
            if isinstance(parsed, dict):
                data = parsed
                break
        except Exception:
            continue

    if data is not None:
        roast = clean_forbidden_patterns(str(data.get("roast") or ""))
        roast = roast.replace("\r\n", " ").replace("\n", " ").strip()
        summary = clean_forbidden_patterns(str(data.get("summary") or ""))
        summary = summary.replace("\r\n", " ").replace("\n", " ").strip()
        summary = _cap_summary(summary, 80)
        if not summary and roast:
            summary = _extract_summary_from_roast(roast)
        return {
            "title": default_title,
            "roast": roast,
            "summary": summary,
        }

    # JSON 解析失败时优雅回退为纯文本清洗
    roast_fb = clean_forbidden_patterns(stripped)
    roast_fb = roast_fb.replace("\r\n", " ").replace("\n", " ").strip()
    return {
        "title": default_title,
        "roast": roast_fb,
        "summary": _extract_summary_from_roast(roast_fb),
    }


def _collect_section_songs(card_data: dict[str, Any] | None, key: str, limit: int = 2) -> list[dict[str, Any]]:
    if not isinstance(card_data, dict):
        return []
    for sec in card_data.get("sections") or []:
        if sec.get("key") == key:
            return list((sec.get("items") or [])[:limit])
    return []


def _spoken_score(score_str: str, is_chuni: bool) -> str:
    """将成绩文本转为圈内口语分数（中二省略后两三位如 1007/10085/1009，舞萌直接数字如 100.45，绝不带万）。"""
    raw = str(score_str or "").strip()
    if not raw:
        return ""
    if is_chuni:
        digits = raw.replace(",", "").strip()
        if digits.isdigit():
            val = int(digits)
            if val >= 100000:
                if val % 1000 == 0:
                    return str(val // 1000)
                if val % 100 == 0:
                    return str(val // 100)
                return str(val // 100)
        return raw
    return raw.rstrip("%").strip()


def fallback_roast(
    game: str,
    profile_summary: str,
    card_data: dict[str, Any] | None = None,
) -> dict[str, str]:
    """旁路模型异常或返回为空时的本地 Sunny 风格保底锐评。"""
    title = default_roast_title(game)
    is_chuni = title.startswith("中二")
    header = (card_data or {}).get("header") or {}
    rating_str = str(header.get("rating_str") or "").strip()
    rating_band = str(header.get("rating_band") or "").strip()
    old_new = str(header.get("old_new_str") or "").strip()

    highlights = _collect_section_songs(card_data, "highlights", 2)
    lowlights = _collect_section_songs(card_data, "lowlights", 1)
    pushes = _collect_section_songs(card_data, "push", 2)

    hl_names = "、".join(
        f"=={it.get('title')}==（=={_spoken_score(str(it.get('score_str') or ''), is_chuni)}==）"
        for it in highlights
        if it.get("title")
    )
    low_names = "、".join(
        f"=={it.get('title')}==（=={_spoken_score(str(it.get('score_str') or ''), is_chuni)}==）"
        for it in lowlights
        if it.get("title")
    )
    push_parts = []
    for it in pushes:
        if it.get("title"):
            reason = str(it.get("reason") or "").strip()
            reason = reason.replace("SSS+", "鸟加").replace("SSS", "鸟").replace("逆诈称", "雅迪")
            push_parts.append(f"=={it.get('title')}==（{reason}）" if reason else f"=={it.get('title')}==")
    push_names = " 和 ".join(push_parts)

    band_txt = f"=={rating_band}==" if rating_band else "当前分段"
    r_txt = f"=={rating_str}==" if rating_str else "这份成绩"
    cap_txt = "==1009==（鸟加）" if is_chuni else "==100.5==（鸟加）"
    pool_txt = "B30+N20" if is_chuni else "B35+B15"

    parts: list[str] = [
        f"家人们，往下一滑看到这个 {r_txt}（{band_txt}）的 {pool_txt} 结构我人直接傻了，{old_new or '底子摆在这'}，这盘面简直固若金汤啊！"
    ]
    if hl_names:
        parts.append(f"就你看这几张硬核招牌：{hl_names}，能打到这个分寸我是真服气的，同分段里属于是直接给你封神的那一档。")
    if low_names:
        parts.append(f"结果你这一看地板区，{low_names} 还挂在下面拖后腿，你告诉我这配置匹配不到一块去是不是该重点表扬一下自己的偏科？")
    if push_names:
        s10_tip = "顺便盯紧 S10 候补池里能顶进 B30 的高性价比曲，" if is_chuni else ""
        parts.append(f"咱就说推分路线已经明牌了：{s10_tip}别去硬啃已经 {cap_txt} 封顶的谱，直接去补 {push_names}，把未封顶的缺口吃透，开香槟也就是几把的事！")
    else:
        parts.append(f"咱就说别去硬刷已经 {cap_txt} 封顶的曲子了，把池底未封顶的中高定数稳稳吃透，涨分一点毛病没有！")

    roast_text = clean_forbidden_patterns("".join(parts))
    if not roast_text and profile_summary:
        roast_text = f"家人们，这份 {r_txt} 成绩底力固若金汤，盯紧未封顶 {cap_txt} 曲目稳步推分就完事了！"

    summary = (
        f"底力固若金汤，补齐 {pushes[0].get('title')} 等未封顶曲稳步涨分！"
        if pushes and pushes[0].get("title")
        else f"分段 {rating_str or '实力'} 在线，避开已封顶谱集中推地板！"
    )
    summary = _cap_summary(summary, 80)
    return {"title": title, "roast": roast_text, "summary": summary}


def _extract_completion_text(resp: Any) -> str:
    if resp is None:
        return ""
    if isinstance(resp, str):
        return resp.strip()
    for attr in ("completion_text", "text", "content"):
        val = getattr(resp, attr, None)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


async def generate_sunny_roast(
    context: Any,
    provider_id: str,
    game: str,
    profile_summary: str,
    card_data: dict[str, Any] | None = None,
) -> dict[str, str]:
    """调用独立旁路大模型生成 Sunny 风格锐评，异常时自动本地保底。"""
    title = default_roast_title(game)
    sys_prompt = build_sunny_system_prompt(game)
    pid = str(provider_id or "").strip()

    provider = None
    try:
        if pid and hasattr(context, "get_provider_by_id"):
            provider = context.get_provider_by_id(pid)
        if provider is None and hasattr(context, "get_using_provider"):
            provider = context.get_using_provider()
    except Exception as exc:  # noqa: BLE001
        logger.warning("chumai_stats 获取锐评模型失败：%s", type(exc).__name__)
        provider = None

    if provider is None:
        logger.warning("chumai_stats 未找到可用锐评 Provider，启用本地保底锐评")
        return fallback_roast(game, profile_summary, card_data)

    try:
        resp = await asyncio.wait_for(
            provider.text_chat(prompt=profile_summary, contexts=[], system_prompt=sys_prompt),
            timeout=35.0,
        )
        raw_text = _extract_completion_text(resp)
        parsed = parse_roast_json(raw_text, title)
        if not parsed.get("roast"):
            return fallback_roast(game, profile_summary, card_data)
        return parsed
    except Exception as exc:  # noqa: BLE001
        logger.warning("chumai_stats 旁路锐评生成异常（%s），启用本地保底", type(exc).__name__)
        return fallback_roast(game, profile_summary, card_data)
