"""卡 87 使用的异步三服榜单查询；不依赖 Bot 命令或渲染。"""
from __future__ import annotations

import asyncio

from .board_records import BoardCatalog, chuni_record_key, first, record_key, rows
from .lxns_client import LxnsApiError
from .rating import _floor_rating_sum, chunithm_single_rating, floor_int, maimai_single_rating, safe_num
from .rinnet_client import RinNetError


class BoardQueryError(Exception):
    """休闲查分时可直接展示的错误。"""

    def __init__(self, message, source_errors=None):
        super().__init__(message)
        self.source_errors = source_errors or {}


def _require_bind(card_id):
    if not str(card_id or "").strip():
        raise BoardQueryError("尚未绑定 RinNET，请先使用 /rinbind <卡号>。")


def _reason(exc):
    if isinstance(exc, (RinNetError, LxnsApiError, BoardQueryError)):
        return str(exc)
    return "成绩接口请求失败，请稍后重试。"


async def _query_sources(game, mode, qq, card_id, lx, rin, catalog, lx_token, df_token, rin_token):
    if mode not in ("all", "lx", "df", "rin"):
        raise BoardQueryError("成绩来源无效，请选择 all、lx、df 或 rin。")
    if mode == "rin":
        _require_bind(card_id)
        if rin is None:
            raise BoardQueryError("尚未配置 RinNET 客户端。")

    async def fetch(source):
        if source == "RIN":
            result = await getattr(rin, f"fetch_{game}")(card_id, catalog=catalog, user_token=rin_token)
            if isinstance(result, dict) and isinstance(result.get("profile"), dict):
                return result["profile"], result
        else:
            method = f"fetch_{'df_' if source == 'DF' else ''}{game}_profile"
            result = await getattr(lx, method)(qq=qq, token=df_token if source == "DF" else lx_token)
            if isinstance(result, tuple) and len(result) == 2 and all(isinstance(x, dict) for x in result):
                return result
        raise BoardQueryError("成绩接口返回格式异常。")

    sources = [mode.upper()] if mode != "all" else ["LX", "DF"]
    if mode == "all" and str(card_id or "").strip() and rin is not None and rin.has_credentials(rin_token):
        sources.append("RIN")
    results = await asyncio.gather(*(fetch(source) for source in sources), return_exceptions=True)
    successes, errors = {}, {}
    for source, result in zip(sources, results):
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, Exception):
            errors[source] = _reason(result)
        else:
            successes[source] = result
    if not successes:
        raise BoardQueryError("未能获取成绩：" + "；".join(f"{s}：{msg}" for s, msg in errors.items()), errors)
    return successes, errors


def _metadata(mode, successes, errors):
    profiles = {s: player for s, (player, _) in successes.items()}
    return dict(source_mode=mode, sources=list(profiles), source_errors=errors,
                profiles=profiles, profile=next(iter(profiles.values())))


def _maimai_rank(row):
    return row["rating"], row["achievements"]


async def query_maimai_board(source_mode, qq, rin_card_id, lxns_client, rinnet_client, catalog,
                             lxns_token="", df_token="", user_rin_token=None) -> dict:
    """同曲同谱取更高 Rating，按新旧池返回 B35+B15。"""
    successes, errors = await _query_sources("maimai", source_mode, qq, rin_card_id, lxns_client,
                                            rinnet_client, catalog, lxns_token, df_token, user_rin_token)
    index = BoardCatalog(catalog, "maimai")
    best = {}
    for source, (_, payload) in successes.items():
        pools = ("b35", "b15") if source == "RIN" else ("standard", "dx")
        for is_new, pool in enumerate(pools):
            for raw in rows(payload.get(pool)):
                row = index.enrich(dict(raw, is_new=first(raw, "is_new", default=bool(is_new))),
                                   prefer_jp=source == "RIN")
                if row is None:
                    continue
                ach = safe_num(row.get("achievements"))
                raw_rating = first(row, "rating", "dx_rating", "ra")
                if row["chart_const"] > 0 and ach > 0:
                    rating = maimai_single_rating(row["chart_const"], ach)
                elif raw_rating is not None:
                    rating = floor_int(raw_rating)
                else:
                    rating = 0
                row.update(rating=rating, dx_rating=rating, achievements=ach, source=source)
                key = record_key(row), row["chart_type"], row["difficulty"]
                if key not in best or _maimai_rank(row) > _maimai_rank(best[key]):
                    best[key] = row
    ordered = sorted(best.values(), key=_maimai_rank, reverse=True)
    b35 = [row for row in ordered if not row["is_new"]][:35]
    b15 = [row for row in ordered if row["is_new"]][:15]
    b35_total = sum(row["rating"] for row in b35)
    b15_total = sum(row["rating"] for row in b15)
    return dict(**_metadata(source_mode, successes, errors), b35=b35, b15=b15,
                b35_total=b35_total, b15_total=b15_total, total_rating=b35_total + b15_total)


def _chuni_rank(row):
    return row["rating"], row["score"]


def _version_name(value):
    return value.strip() if isinstance(value, str) else ""


async def query_chunithm_board(source_mode, qq, rin_card_id, lxns_client, rinnet_client, catalog,
                                lxns_token="", df_token="", user_rin_token=None) -> dict:
    """三服汇总全曲 B30；单服按属地口径返回互斥的 B30 + N20。"""
    successes, errors = await _query_sources("chunithm", source_mode, qq, rin_card_id, lxns_client,
                                            rinnet_client, catalog, lxns_token, df_token, user_rin_token)
    index = BoardCatalog(catalog, "chunithm")
    versions = catalog.get("versions") if isinstance(catalog, dict) else None
    versions = versions if isinstance(versions, dict) else {}
    has_n20 = source_mode != "all"
    is_cn = source_mode in ("lx", "df")
    new_pools = ("new_bests", "new")
    pools = ("bests", "best", *new_pools)
    if not is_cn:
        pools += ("selections", "selection_bests", "top", "all_records")

    best, new_best = {}, {}
    # 合池延用同谱先比分数的规则；单服取同谱最高 Rating，再比较分数。
    rank = _chuni_rank if has_n20 else lambda r: (r["score"], r["rating"])
    for source, (_, payload) in successes.items():
        for pool in pools:
            for raw in rows(payload.get(pool)):
                row = index.enrich(raw, prefer_jp=not is_cn, prefer_source_const=source == "RIN")
                if row is None:
                    continue
                score = int(safe_num(row.get("score")))
                rating = chunithm_single_rating(row["chart_const"], score)
                row.update(score=score, rating=rating, source=source)
                key = chuni_record_key(row)
                dest = new_best if has_n20 and pool in new_pools else best
                if key not in dest or rank(row) > rank(dest[key]):
                    dest[key] = row

    region_label = ""
    if is_cn:
        cn_ver = _version_name(versions.get("chunithm_cn_latest"))
        region_label = f"国服 {cn_ver}" if cn_ver else "国服"
    elif has_n20:
        jp_latest = next((name for entry in reversed(rows(versions.get("chunithm")))
                          if (name := _version_name(entry.get("version")))), "")
        region_label = f"日服 {jp_latest}" if jp_latest else "日服"
        source_new_keys = new_best.keys()
        # 日服先合并所有记录再划榜。缺少版本列表时，只信任来源的新歌榜分组。
        for key, row in new_best.items():
            if key not in best or rank(row) > rank(best[key]):
                best[key] = row
        new_best = {key: row for key, row in best.items() if (
            _version_name(row.get("version")).casefold() == jp_latest.casefold() if jp_latest
            else key in source_new_keys
        )}

    # 在截取前保证池间互斥；即使新歌掉出前 20，也不能回流到旧曲榜。
    b30 = sorted((row for key, row in best.items() if key not in new_best), key=_chuni_rank, reverse=True)[:30]
    n20 = sorted(new_best.values(), key=_chuni_rank, reverse=True)[:20]
    b30_ratings = [row["rating"] for row in b30]
    n20_ratings = [row["rating"] for row in n20]
    b30_avg = _floor_rating_sum(b30_ratings, 30, 30, 2)
    n20_avg = _floor_rating_sum(n20_ratings, 20, len(n20), 2) if n20 else 0.0
    total_rating = _floor_rating_sum(b30_ratings + n20_ratings, 50, 50, 2) if has_n20 else b30_avg
    return dict(**_metadata(source_mode, successes, errors), b30=b30, b30_avg=b30_avg,
                n20=n20, n20_avg=n20_avg, total_rating=total_rating, has_n20=has_n20, region_label=region_label)


async def query_ongeki_board(rin_card_id, rinnet_client, catalog, user_rin_token=None) -> dict:
    """音击仅有 RinNET 数据源；客户端已标准化并计算 B110。"""
    _require_bind(rin_card_id)
    if rinnet_client is None:
        raise BoardQueryError("尚未配置 RinNET 客户端。")
    return await rinnet_client.fetch_ongeki(rin_card_id, catalog=catalog, user_token=user_rin_token)
