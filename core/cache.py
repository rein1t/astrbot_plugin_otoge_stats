# -*- coding: utf-8 -*-
"""本地磁盘 JSON 缓存与单源容错刷新管理。"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Callable

from .lxns_client import URLS, ChumaiHttpClient
from .parsers import (
    build_chunithm_catalog,
    build_maimai_catalog,
    compute_chunirec_verdicts,
    parse_chunirec_html,
)


class ChumaiCache:
    """管理多源原始缓存落盘与内存融合曲库索引。"""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.sources_dir = self.data_dir / "sources"
        self.meta_path = self.data_dir / "meta.json"
        self.catalog: dict[str, list[dict[str, Any]]] = {"maimai": [], "chunithm": []}
        self.raw_sources: dict[str, Any] = {}
        self.last_refresh_ts: float = 0.0
        self._lock = asyncio.Lock()

    def _ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sources_dir.mkdir(parents=True, exist_ok=True)

    def _source_file(self, key: str) -> Path:
        return self.sources_dir / f"{key}.json"

    def _read_json(self, path: Path) -> Any:
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _write_json(self, path: Path, data: Any) -> None:
        self._ensure_dirs()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def load_from_disk(
        self,
        enable_jp_diff: bool = True,
        enable_chunirec_stats: bool = True,
    ) -> dict[str, int]:
        """启动时同步快速加载本地已有缓存并构建内存索引。"""
        meta = self._read_json(self.meta_path)
        if isinstance(meta, dict):
            self.last_refresh_ts = float(meta.get("last_refresh_ts") or 0.0)

        keys = (
            "lxns_mai_songs",
            "lxns_mai_aliases",
            "lxns_chu_songs",
            "lxns_chu_aliases",
            "df_mai_stats",
            "df_chu_music",
            "otoge_mai",
            "otoge_chu",
            "chunirec_exp",
            "chunirec_mas",
            "chunirec_ult",
            "chunirec_records",
        )
        for k in keys:
            val = self._read_json(self._source_file(k))
            if val is not None:
                self.raw_sources[k] = val

        self._rebuild_catalog(
            enable_jp_diff=enable_jp_diff,
            enable_chunirec_stats=enable_chunirec_stats,
        )
        return {
            "maimai": len(self.catalog["maimai"]),
            "chunithm": len(self.catalog["chunithm"]),
        }

    def _merged_chunirec_records(self) -> list[dict[str, Any]] | None:
        per_diff: list[dict[str, Any]] = []
        for diff_name in ("exp", "mas", "ult"):
            part = self.raw_sources.get(f"chunirec_{diff_name}")
            if isinstance(part, list) and part:
                per_diff.extend(part)
        if per_diff:
            return compute_chunirec_verdicts(per_diff)
        legacy = self.raw_sources.get("chunirec_records")
        return legacy if isinstance(legacy, list) else None

    def _rebuild_catalog(self, enable_jp_diff: bool, enable_chunirec_stats: bool) -> None:
        otoge_mai = self.raw_sources.get("otoge_mai") if enable_jp_diff else None
        otoge_chu = self.raw_sources.get("otoge_chu") if enable_jp_diff else None
        chunirec = self._merged_chunirec_records() if enable_chunirec_stats else None

        self.catalog["maimai"] = build_maimai_catalog(
            lxns_songs=self.raw_sources.get("lxns_mai_songs"),
            lxns_aliases=self.raw_sources.get("lxns_mai_aliases"),
            df_stats=self.raw_sources.get("df_mai_stats"),
            otoge_mai=otoge_mai,
        )
        self.catalog["chunithm"] = build_chunithm_catalog(
            lxns_songs=self.raw_sources.get("lxns_chu_songs"),
            lxns_aliases=self.raw_sources.get("lxns_chu_aliases"),
            df_chu_music=self.raw_sources.get("df_chu_music"),
            otoge_chu=otoge_chu,
            chunirec_stats=chunirec,
        )

    def needs_refresh(self, refresh_hours: int) -> bool:
        if not self.catalog["maimai"] and not self.catalog["chunithm"]:
            return True
        interval_sec = max(1, int(refresh_hours or 24)) * 3600
        return (time.time() - self.last_refresh_ts) >= interval_sec

    async def refresh_all(
        self,
        client: ChumaiHttpClient,
        enable_jp_diff: bool = True,
        enable_chunirec_stats: bool = True,
        warn_fn: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """拉取全部已启用数据源；单个源失败时保留旧缓存并记录警告，全程加锁且重活走线程池。"""
        async with self._lock:
            errors: dict[str, str] = {}
            json_keys = [
                "lxns_mai_songs",
                "lxns_mai_aliases",
                "lxns_chu_songs",
                "lxns_chu_aliases",
                "df_mai_stats",
                "df_chu_music",
            ]
            if enable_jp_diff:
                json_keys.extend(["otoge_mai", "otoge_chu"])

            for key in json_keys:
                try:
                    data = await client.fetch_json(URLS[key])
                    if data is not None:
                        self.raw_sources[key] = data
                        await asyncio.to_thread(self._write_json, self._source_file(key), data)
                except Exception as exc:  # noqa: BLE001
                    msg = f"{key}: {exc}"
                    errors[key] = str(exc)
                    if warn_fn:
                        warn_fn(f"刷新数据源失败（保留旧缓存）{msg}")

            if enable_chunirec_stats:
                any_chunirec_ok = False
                for diff_name in ("exp", "mas", "ult"):
                    url_key = f"chunirec_{diff_name}"
                    try:
                        html = await client.fetch_text(URLS[url_key])
                        parsed = await asyncio.to_thread(parse_chunirec_html, html, diff_name)
                        if parsed:
                            self.raw_sources[url_key] = parsed
                            await asyncio.to_thread(self._write_json, self._source_file(url_key), parsed)
                            any_chunirec_ok = True
                    except Exception as exc:  # noqa: BLE001
                        errors[url_key] = str(exc)
                        if warn_fn:
                            warn_fn(f"刷新数据源失败（保留旧缓存）{url_key}: {exc}")
                if any_chunirec_ok:
                    merged = await asyncio.to_thread(self._merged_chunirec_records)
                    if merged is not None:
                        self.raw_sources["chunirec_records"] = merged
                        await asyncio.to_thread(
                            self._write_json, self._source_file("chunirec_records"), merged
                        )

            await asyncio.to_thread(
                self._rebuild_catalog,
                enable_jp_diff,
                enable_chunirec_stats,
            )
            self.last_refresh_ts = time.time()
            await asyncio.to_thread(
                self._write_json, self.meta_path, {"last_refresh_ts": self.last_refresh_ts}
            )

            return {
                "maimai_songs": len(self.catalog["maimai"]),
                "chunithm_songs": len(self.catalog["chunithm"]),
                "chunirec_records": len(self.raw_sources.get("chunirec_records") or []),
                "errors": errors,
            }
