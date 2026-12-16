# -*- coding: utf-8 -*-
"""本地磁盘 JSON 缓存与单源容错刷新管理。"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Callable

from .extra_catalog import EXTRA_GAMES, EXTRA_SOURCES, build_extra_catalog, valid_extra_source
from .iidx_catalog import (
    IIDX_BPM_SOURCE, IIDX_SOURCES, IIDX_TACHI_FILES, _song_id, build_iidx_catalog,
    compact_iidx_charts, parse_textage_bpm, validate_iidx_songs,
)
from .lxns_client import FALLBACK_URLS, MIRROR_URLS, SEGA_TACHI_SOURCES, URLS, ChumaiHttpClient
from .parsers import (
    _extract_song_list,
    _merge_gcm_maps,
    apply_tachi_sega_ids,
    build_chunithm_catalog,
    build_maimai_catalog,
    build_ongeki_catalog,
    compact_tachi_sega_ids,
    compute_chunirec_verdicts,
    extract_arcade_versions,
    normalize_title,
    parse_chunirec_html,
    parse_community_chu_aliases,
    parse_gcm_tsv_aliases,
    parse_yuzu_aliases,
    propagate_cross_game_aliases,
)


_SEGA_ID_SOURCE = "tachi_sega_ids"
_ARCADE_SOURCES = {"maimai": "arcade_mai", "chunithm": "arcade_chu", "ongeki": "arcade_geki"}
_EXTRA_ARCADE = {game: f"arcade_{game}" for game in EXTRA_GAMES}
_ALL_ARCADE = {**_ARCADE_SOURCES, **_EXTRA_ARCADE}
_EXTRA_KEYS = (*_EXTRA_ARCADE.values(), *EXTRA_SOURCES)
_SONG_GAMES = (*_ALL_ARCADE, "iidx")
_GCM_ALIAS_KEYS = (
    "gcm_mai_aliases_en",
    "gcm_mai_aliases_ja",
    "gcm_chu_aliases_en",
    "gcm_chu_aliases_ja",
    "gcm_geki_aliases_en",
    "gcm_geki_aliases_ja",
)
_ONGEKI_CURATED_ALIAS_PATH = Path(__file__).resolve().parent.parent / "assets" / "ongeki_aliases.json"


_OTOGE_CURATED_ALIAS_PATH = _ONGEKI_CURATED_ALIAS_PATH.with_name("otoge_aliases.json")


def _chunithm_cn_latest(df_music, lx_music) -> str:
    """取两源最高版本号；水鱼缺版本号时按歌曲 ID 或唯一曲名对照落雪。"""
    def number(value):
        text = str(value).strip()
        return int(text) if text.isascii() and text.isdecimal() else 0

    lx_by_id, lx_by_title = {}, {}
    latest = 0
    for song in _extract_song_list(lx_music):
        version = number(song.get("version"))
        latest = max(latest, version)
        if sid := number(song.get("id")):
            lx_by_id[sid] = max(lx_by_id.get(sid, 0), version)
        if title := normalize_title(song.get("title")):
            lx_by_title.setdefault(title, set()).add(version)

    labels = {}
    for song in _extract_song_list(df_music):
        version = number(song.get("version")) or lx_by_id.get(number(song.get("id")), 0)
        if not version:
            matches = lx_by_title.get(normalize_title(song.get("title")), ())
            if len(matches) == 1:  # 同名异曲无法确定版本时不猜测
                version = next(iter(matches))
        latest = max(latest, version)
        label = song.get("from")
        if version and isinstance(label, str):
            if label := label.strip().removeprefix("CHUNITHM ").strip():
                labels.setdefault(version, label)
    return labels.get(latest, "")


class ChumaiCache:
    """管理多源原始缓存落盘与内存融合曲库索引。"""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.sources_dir = self.data_dir / "sources"
        self.meta_path = self.data_dir / "meta.json"
        self.catalog: dict[str, Any] = {}
        self.raw_sources: dict[str, Any] = {}
        self.last_refresh_ts: float = 0.0
        self._lock = asyncio.Lock()
        self.rebuild_catalog()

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
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)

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
            *_ALL_ARCADE.values(),
            *EXTRA_SOURCES,
            *IIDX_SOURCES,
            _SEGA_ID_SOURCE,
            "lxns_mai_songs",
            "lxns_mai_aliases",
            "yuzu_mai_aliases",
            "lxns_chu_songs",
            "lxns_chu_aliases",
            "community_chu_aliases",
            *_GCM_ALIAS_KEYS,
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

        self.rebuild_catalog(
            enable_jp_diff=enable_jp_diff,
            enable_chunirec_stats=enable_chunirec_stats,
        )
        return {game: len(self.catalog[game]) for game in _SONG_GAMES}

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

    def rebuild_catalog(self, enable_jp_diff: bool = True, enable_chunirec_stats: bool = True) -> None:
        """融合缓存数据，并一次性发布新曲库和索引。"""
        arcade = {game: self.raw_sources.get(key) for game, key in _ALL_ARCADE.items()}
        catalog: dict[str, Any] = {}
        otoge_mai = self.raw_sources.get("otoge_mai") if enable_jp_diff else None
        otoge_chu = self.raw_sources.get("otoge_chu") if enable_jp_diff else None
        chunirec = self._merged_chunirec_records() if enable_chunirec_stats else None

        mai_gcm = _merge_gcm_maps(
            self.raw_sources.get("gcm_mai_aliases_en"),
            self.raw_sources.get("gcm_mai_aliases_ja"),
        )
        chu_gcm = _merge_gcm_maps(
            self.raw_sources.get("gcm_chu_aliases_en"),
            self.raw_sources.get("gcm_chu_aliases_ja"),
        )
        geki_gcm = _merge_gcm_maps(
            self.raw_sources.get("gcm_geki_aliases_en"),
            self.raw_sources.get("gcm_geki_aliases_ja"),
        )
        curated_ongeki = self._read_json(_ONGEKI_CURATED_ALIAS_PATH)
        if not isinstance(curated_ongeki, dict):
            curated_ongeki = {}

        catalog["maimai"] = build_maimai_catalog(
            lxns_songs=self.raw_sources.get("lxns_mai_songs"),
            lxns_aliases=self.raw_sources.get("lxns_mai_aliases"),
            df_stats=self.raw_sources.get("df_mai_stats"),
            otoge_mai=otoge_mai,
            arcade_data=arcade["maimai"],
            yuzu_aliases=self.raw_sources.get("yuzu_mai_aliases"),
            gcm_aliases=mai_gcm,
        )
        catalog["chunithm"] = build_chunithm_catalog(
            lxns_songs=self.raw_sources.get("lxns_chu_songs"),
            lxns_aliases=self.raw_sources.get("lxns_chu_aliases"),
            df_chu_music=self.raw_sources.get("df_chu_music"),
            otoge_chu=otoge_chu,
            chunirec_stats=chunirec,
            arcade_data=arcade["chunithm"],
            community_aliases=self.raw_sources.get("community_chu_aliases"),
            gcm_aliases=chu_gcm,
        )
        catalog["ongeki"] = build_ongeki_catalog(
            arcade["ongeki"],
            curated_aliases=curated_ongeki,
            gcm_aliases=geki_gcm,
        )
        sega_ids = self.raw_sources.get(_SEGA_ID_SOURCE)
        if isinstance(sega_ids, dict):
            for game in SEGA_TACHI_SOURCES:
                apply_tachi_sega_ids(catalog[game], sega_ids.get(game), game)
        curated_extra = self._read_json(_OTOGE_CURATED_ALIAS_PATH)
        if not isinstance(curated_extra, dict):
            curated_extra = {}
        for game in EXTRA_GAMES:
            supplement_key = "taiko_wiki" if game == "taiko" else f"tachi_{game}"
            catalog[game] = build_extra_catalog(
                game, arcade[game], self.raw_sources.get(supplement_key), curated=curated_extra.get(game),
                ese=self.raw_sources.get("taiko_ese_aliases"),
            )
        catalog["iidx"] = build_iidx_catalog(
            *(self.raw_sources.get(key) for key in IIDX_SOURCES), curated=curated_extra.get("iidx"),
        )
        propagate_cross_game_aliases(catalog)
        catalog["versions"] = {game: extract_arcade_versions(data) for game, data in arcade.items()}
        catalog["versions"]["chunithm_cn_latest"] = _chunithm_cn_latest(
            self.raw_sources.get("df_chu_music"), self.raw_sources.get("lxns_chu_songs"),
        )
        catalog["alias_stats"] = {
            game: {
                "songs": sum(1 for s in catalog[game] if s.get("aliases")),
                "aliases": sum(len(s.get("aliases") or ()) for s in catalog[game]),
            }
            for game in _SONG_GAMES
        }
        indexes = {}
        for game in _SONG_GAMES:
            by_id: dict[str, dict[str, Any]] = {}
            by_title: dict[str, dict[str, Any]] = {}
            # 落雪 ID 优先；arcade ID 和别名只补充没有被占用的键。
            for song in catalog[game]:
                if song.get("id") is not None:
                    by_id.setdefault(str(song["id"]), song)
                by_title.setdefault(song["norm_title"], song)
            for song in catalog[game]:
                arcade_id = song.get("arcade_id")
                if arcade_id is not None and str(arcade_id).strip():
                    by_id.setdefault(str(arcade_id).strip(), song)
                for sid in (*song.get("in_game_ids", ()), *song.get("alt_ids", ())):
                    by_id.setdefault(str(sid), song)
                for name in song.get("aliases", ()):
                    if norm := normalize_title(name):
                        by_title.setdefault(norm, song)
            indexes[game] = {"by_id": by_id, "by_title": by_title}
        catalog["indexes"] = indexes
        self.catalog = catalog

    def find_song(self, game: str, song_id: Any = None, title: str = "") -> dict[str, Any] | None:
        return find_catalog_song(self.catalog, game, song_id, title)

    def get_song_image_name(self, game: str, song_id: Any = None, title: str = "") -> str:
        song = self.find_song(game, song_id, title)
        return str(song.get("image_name") or "") if song else ""

    def needs_refresh(self, refresh_hours: int) -> bool:
        if not any(self.catalog[game] for game in _ARCADE_SOURCES):
            return True
        # Upgrades from the original three-game cache should pick up the new
        # sources immediately, without waiting for the next scheduled refresh.
        if (not any(key in self.raw_sources for key in _EXTRA_KEYS)
                or not all(key in self.raw_sources for key in IIDX_TACHI_FILES)
                or _SEGA_ID_SOURCE not in self.raw_sources):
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

            def _record_error(key: str, exc: Exception) -> None:
                detail = str(exc)
                reason = f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__
                errors[key] = reason
                if warn_fn:
                    warn_fn(f"刷新数据源失败（保留旧缓存）{key}: {reason}")

            json_keys = [
                *_ARCADE_SOURCES.values(),
                "lxns_mai_songs",
                "lxns_mai_aliases",
                "yuzu_mai_aliases",
                "lxns_chu_songs",
                "lxns_chu_aliases",
                "community_chu_aliases",
                "df_mai_stats",
                "df_chu_music",
            ]
            if enable_jp_diff:
                json_keys.extend(["otoge_mai", "otoge_chu"])

            async def _fetch_with_fallback(key: str, loader: Callable[[str], Any]) -> Any:
                mirrors = MIRROR_URLS.get(key, ())
                if key in FALLBACK_URLS:
                    mirrors = (*mirrors, FALLBACK_URLS[key])
                urls = (URLS[key], *mirrors)
                for idx, url in enumerate(urls):
                    try:
                        return await loader(url)
                    except Exception:
                        if idx == len(urls) - 1:
                            raise

            async def _load_json_source(key: str, url: str) -> Any:
                data = await client.fetch_json(url)
                if data is None or (key in _ARCADE_SOURCES.values() and not (
                    isinstance(data, dict) and isinstance(data.get("songs"), list)
                )):
                    raise ValueError("数据源返回无效曲库")
                if key in _EXTRA_KEYS and not await asyncio.to_thread(valid_extra_source, key, data):
                    raise ValueError("新游曲库或社区数据为空或格式无效")
                if key == "yuzu_mai_aliases":
                    if isinstance(data, dict):
                        sc = data.get("status_code")
                        if sc is not None and sc != 200:
                            raise ValueError(f"柚子别名接口返回异常 status_code={sc}")
                        code = data.get("code")
                        if code is not None and code not in (0, 200):
                            raise ValueError(f"柚子别名接口返回异常 code={code}")
                    by_id, by_title = await asyncio.to_thread(parse_yuzu_aliases, data)
                    if not by_id and not by_title:
                        raise ValueError("柚子别名数据为空或格式无效")
                elif key == "community_chu_aliases":
                    comm = await asyncio.to_thread(parse_community_chu_aliases, data)
                    if not comm:
                        raise ValueError("中二社区别名数据为空或格式无效")
                return data

            async def _refresh_json(key: str) -> None:
                try:
                    # Source validation (including wiki dates) must succeed before disk or memory publication.
                    data = await _fetch_with_fallback(key, lambda url, k=key: _load_json_source(k, url))
                    await asyncio.to_thread(self._write_json, self._source_file(key), data)
                    self.raw_sources[key] = data
                except Exception as exc:  # noqa: BLE001
                    _record_error(key, exc)

            def _parse_iidx_json(key: str, payload: bytes) -> Any:
                rows = json.loads(payload)
                if key == "tachi_iidx":
                    return validate_iidx_songs(rows)
                songs = self.raw_sources.get("tachi_iidx") or ()
                return compact_iidx_charts(rows, known_song_ids={_song_id(song["id"]) for song in songs})

            async def _load_iidx_json(key: str, url: str) -> Any:
                payload = await client.fetch_iidx_bytes(url)
                return await asyncio.to_thread(_parse_iidx_json, key, payload)

            async def _load_iidx_bpm() -> Any:
                titles = await client.fetch_iidx_bytes(URLS["iidx_textage_titles"])
                data = await client.fetch_iidx_bytes(URLS["iidx_textage_data"])
                return await asyncio.to_thread(parse_textage_bpm, titles, data)

            async def _refresh_iidx(key: str) -> None:
                try:
                    data = (await _load_iidx_bpm() if key == IIDX_BPM_SOURCE else
                            await _fetch_with_fallback(key, lambda url: _load_iidx_json(key, url)))
                    await asyncio.to_thread(self._write_json, self._source_file(key), data)
                    self.raw_sources[key] = data
                except Exception as exc:  # noqa: BLE001
                    _record_error(key, exc)

            for key in json_keys:
                await _refresh_json(key)
            await asyncio.gather(*(_refresh_json(key) for key in _EXTRA_KEYS))

            # Parse/compact one large seed at a time; the original JSON never enters raw_sources.
            for key in IIDX_SOURCES:
                await _refresh_iidx(key)

            async def _load_sega_ids(game, song_key, chart_key):
                async def load_songs(url):
                    data = await client.fetch_json(url)
                    if not isinstance(data, list) or not data:
                        raise ValueError("Tachi SEGA 曲库为空或格式无效")
                    return data

                songs = await _fetch_with_fallback(song_key, load_songs)

                async def load_charts(url):
                    charts = await client.fetch_json(url)
                    return await asyncio.to_thread(compact_tachi_sega_ids, songs, charts, game)

                return await _fetch_with_fallback(chart_key, load_charts)

            # Each game's raw chart payload dies here before fetching the next game.
            updates = {}
            for game, (song_key, chart_key) in SEGA_TACHI_SOURCES.items():
                try:
                    updates[game] = await _load_sega_ids(game, song_key, chart_key)
                except Exception as exc:
                    _record_error(f"{_SEGA_ID_SOURCE}:{game}", exc)
            if updates:
                previous = self.raw_sources.get(_SEGA_ID_SOURCE)
                merged_ids = {**(previous if isinstance(previous, dict) else {}), **updates}
                try:
                    await asyncio.to_thread(self._write_json, self._source_file(_SEGA_ID_SOURCE), merged_ids)
                    self.raw_sources[_SEGA_ID_SOURCE] = merged_ids
                except Exception as exc:
                    _record_error(_SEGA_ID_SOURCE, exc)

            async def _load_gcm_source(url: str) -> dict[str, list[str]]:
                tsv_text = await client.fetch_text(url)
                parsed = await asyncio.to_thread(parse_gcm_tsv_aliases, tsv_text)
                if not parsed:
                    raise ValueError("GCM 别名表为空")
                return parsed

            for key in _GCM_ALIAS_KEYS:
                try:
                    parsed = await _fetch_with_fallback(key, _load_gcm_source)
                    await asyncio.to_thread(self._write_json, self._source_file(key), parsed)
                    self.raw_sources[key] = parsed
                except Exception as exc:  # noqa: BLE001
                    _record_error(key, exc)

            if enable_chunirec_stats:
                any_chunirec_ok = False
                for diff_name in ("exp", "mas", "ult"):
                    url_key = f"chunirec_{diff_name}"
                    try:
                        html = await client.fetch_text(URLS[url_key])
                        parsed = await asyncio.to_thread(parse_chunirec_html, html, diff_name)
                        if parsed:
                            await asyncio.to_thread(self._write_json, self._source_file(url_key), parsed)
                            self.raw_sources[url_key] = parsed
                            any_chunirec_ok = True
                    except Exception as exc:  # noqa: BLE001
                        _record_error(url_key, exc)
                if any_chunirec_ok:
                    merged = await asyncio.to_thread(self._merged_chunirec_records)
                    if merged is not None:
                        self.raw_sources["chunirec_records"] = merged
                        await asyncio.to_thread(
                            self._write_json, self._source_file("chunirec_records"), merged
                        )

            await asyncio.to_thread(
                self.rebuild_catalog,
                enable_jp_diff,
                enable_chunirec_stats,
            )
            self.last_refresh_ts = time.time()
            await asyncio.to_thread(
                self._write_json, self.meta_path, {"last_refresh_ts": self.last_refresh_ts}
            )

            return {
                **{f"{game}_songs": len(self.catalog[game]) for game in _SONG_GAMES},
                "chunirec_records": len(self.raw_sources.get("chunirec_records") or []),
                "alias_stats": self.catalog.get("alias_stats", {}),
                "errors": errors,
            }

def find_catalog_song(
    catalog: dict[str, Any], game: str, song_id: Any = None, title: str = "",
) -> dict[str, Any] | None:
    """按索引查找曲目，优先精确 ID，其次舞萌 DX ID、规范化原名或别名。"""
    index = catalog.get("indexes", {}).get(game)
    if not index:
        return None
    key = str(song_id).strip() if song_id is not None else ""
    song = index["by_id"].get(key)
    if song is None and game == "maimai" and key.isascii() and key.isdecimal() and len(key) == 5:
        song = index["by_id"].get(str(int(key) % 10000))
    return song if song is not None else index["by_title"].get(normalize_title(title))
