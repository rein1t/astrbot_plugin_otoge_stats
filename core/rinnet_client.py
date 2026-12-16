"""RinNET 游戏端直连 / Portal JWT 客户端与三游戏成绩标准化。"""
from __future__ import annotations

import asyncio
import json
import struct
import urllib.parse
import zlib

import aiohttp

from ._aime_aes import AES128ECB
from .binds import RinBindStore
from .board_records import BoardCatalog, chart_type, first, number_id, rows
from .rating import (
    aggregate_ongeki_b110,
    calc_ongeki_plat_rating,
    calc_ongeki_tech_rating,
    chunithm_single_rating,
    maimai_single_rating,
    safe_num,
)


class RinNetError(Exception):
    """只包含安全的本地化错误文本，不转发上游响应体。"""

    def __init__(self, message: str, status_code: int = 0):
        super().__init__(message)
        self.status_code = status_code


_AIME_MAGIC = 0xA13E
_AIME_HEADER = struct.Struct("<HHHHH4sI11s3x")
_AIME_AES = AES128ECB(b"Copyright(C)SEGA")
# Title Server 路由和 AimeDB 使用的固定协议标识，不从个人绑定读取。
_TITLE_ROUTE_ID = "A63E01A8888"
_CHUNI_PATH = f"/ChusanServlet/2.50/{_TITLE_ROUTE_ID}/ChuniServlet"


def validate_rinnet_base_url(base_url: str, *, protocol: str = "game") -> None:
    """禁止 URL 内嵌凭证；远程明文 HTTP 只用于免登录的游戏端协议。"""
    if protocol not in ("game", "portal"):
        raise RinNetError("RinNET 协议设置无效，请选择 game 或 portal。")
    try:
        parsed = urllib.parse.urlsplit(str(base_url or "").strip())
        host = parsed.hostname
        _ = parsed.port  # 校验 URL 端口（AimeDB 不使用该端口）。
    except ValueError:
        raise RinNetError("RinNET 服务地址无效。") from None
    if host and parsed.username is None and not parsed.query and not parsed.fragment:
        if parsed.scheme == "https":
            return
        if parsed.scheme == "http":
            if protocol == "game" or host in ("127.0.0.1", "localhost", "::1"):
                return
            raise RinNetError("RinNET Portal 必须使用 HTTPS（仅本机地址允许 HTTP）。")
    schemes = "http:// 或 https://" if protocol == "game" else "https://"
    raise RinNetError(f"RinNET 服务地址无效：请使用 {schemes}，且不要在 URL 中嵌入凭证。")


def _wire_flag(value):
    return value is True or str(value).lower() in ("true", "1")


class RinNetClient:
    def __init__(self, base_url, username="", password="", access_token="", refresh_token="",
                 timeout=15.0, session=None, *, protocol="game", aimedb_port=22345):
        if protocol not in ("game", "portal"):
            raise RinNetError("RinNET 协议设置无效，请选择 game 或 portal。")
        self.base_url = base_url.strip().rstrip("/")
        self.protocol = protocol
        self.aimedb_port = aimedb_port
        self._aime_cache = {}
        self._aime_lock = asyncio.Lock()
        self.username = username
        self.password = password
        self.access_token = (access_token or "").strip()
        self.refresh_token = (refresh_token or "").strip()
        self._token_type = "Bearer"
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session = session
        self._owns_session = session is None
        # 仅 Portal 可使用调用方会话；游戏端隔离默认头、auth、cookie 和请求钩子。
        self._game_session = None
        self._auth_lock = asyncio.Lock()
        self._refresh_revision = 0
        self._refresh_failed = False

    def has_credentials(self, user_token=None):
        if self.protocol == "game":
            return bool(self.base_url)
        return bool((user_token or "").strip() or self.access_token or self.refresh_token
                    or (self.username and self.password))

    async def close(self):
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None
        if self._game_session is not None:
            await self._game_session.close()
            self._game_session = None

    @staticmethod
    def _aime_request(cmd, access_code):
        header = _AIME_HEADER.pack(_AIME_MAGIC, 0x3087, cmd, 48, 0, b"SDEZ", 123, _TITLE_ROUTE_ID.encode("ascii"))
        return _AIME_AES.encrypt(header + bytes.fromhex(access_code) + bytes(6))

    async def _aime_lookup(self, host, access_code, cmd):
        reader, writer = await asyncio.open_connection(host, self.aimedb_port)
        try:
            writer.write(self._aime_request(cmd, access_code))
            await writer.drain()
            first_block = await reader.readexactly(16)
            magic, _, _, rlen, status = struct.unpack_from("<5H", _AIME_AES.decrypt(first_block))
            if magic != _AIME_MAGIC or not 32 <= rlen <= 4096 or rlen % 16:
                raise RinNetError("RinNET AimeDB 返回数据格式异常。")
            rest = _AIME_AES.decrypt(await reader.readexactly(rlen - 16))
            if status != 1:
                return None
            if rlen < 36:
                raise RinNetError("RinNET AimeDB 响应缺少用户 ID。")
            return struct.unpack_from("<I", rest, 0x20 - 16)[0] or None
        finally:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
            except (OSError, asyncio.TimeoutError):
                # 关闭失败不覆盖读取错误；CancelledError 刻意透传。
                pass

    async def _resolve_user_id(self, aime_id):
        try:
            code = RinBindStore.normalize_card_id(aime_id)
        except ValueError as exc:
            raise RinNetError(str(exc)) from None
        if len(code) <= 10:
            return int(code)  # 绑定和查询共用 32 位正整数校验。
        code = code.zfill(20)
        validate_rinnet_base_url(self.base_url, protocol=self.protocol)
        host = urllib.parse.urlsplit(self.base_url).hostname
        async with self._aime_lock:
            if code in self._aime_cache:
                return self._aime_cache[code]
            missed = False
            error = None
            for cmd in (0x000F, 0x0004):
                try:
                    uid = await asyncio.wait_for(self._aime_lookup(host, code, cmd), self._timeout.total)
                except asyncio.TimeoutError:
                    error = RinNetError("请求 RinNET AimeDB 超时，请稍后重试。")
                except (OSError, asyncio.IncompleteReadError):
                    error = RinNetError("RinNET AimeDB 连接失败，请检查服务地址和端口。")
                except RinNetError as exc:
                    error = exc
                else:
                    if uid:
                        self._aime_cache[code] = uid
                        return uid
                    missed = True
            if missed:
                raise RinNetError("该卡号尚未在 RinNET AimeDB 注册，请确认卡号后重试。")
            raise error

    async def _game_post(self, path, payload):
        validate_rinnet_base_url(self.base_url, protocol="game")
        try:
            if self._game_session is None:
                self._game_session = aiohttp.ClientSession(timeout=self._timeout, cookie_jar=aiohttp.DummyCookieJar(),
                                                           trust_env=False)
            async with self._game_session.request(
                "POST", self.base_url + path, allow_redirects=False, auto_decompress=False,
                headers={"Content-Type": "application/json", "Content-Encoding": "deflate"},
                data=zlib.compress(json.dumps(payload).encode("utf-8")),
            ) as resp:
                if not 200 <= resp.status < 300:
                    raise RinNetError(f"RinNET 游戏端请求失败（HTTP {resp.status}）。", resp.status)
                body = await resp.read()
            try:
                body = zlib.decompress(body)
            except zlib.error:
                pass
            data = json.loads(body.decode("utf-8")) if body.strip() else None
        except asyncio.TimeoutError:
            raise RinNetError("请求 RinNET 超时，请稍后重试。") from None
        except aiohttp.ClientError:
            raise RinNetError("RinNET 网络请求失败，请检查服务地址或稍后重试。") from None
        except ValueError:
            raise RinNetError("RinNET 返回数据格式异常。") from None
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise RinNetError("RinNET 返回数据格式异常。")
        return data

    async def _game_music_pages(self, path, uid, *, max_count, max_pages, stringify=False):
        idx = 0
        for _ in range(max_pages):
            payload = dict(userId=uid, nextIndex=idx, maxCount=max_count)
            if stringify:
                payload = {key: str(value) for key, value in payload.items()}
            data = await self._game_post(f"{path}/GetUserMusicApi", payload)
            groups = rows(data.get("userMusicList"))
            if not groups:
                break
            yield [row for group in groups for row in rows(group.get("userMusicDetailList"))]
            next_idx = number_id(data.get("nextIndex"))
            if not isinstance(next_idx, int) or next_idx <= idx:
                break
            idx = next_idx

    async def _request(self, method, path, **kwargs):
        validate_rinnet_base_url(self.base_url, protocol="portal")
        try:
            if self._session is None:
                self._session = aiohttp.ClientSession(timeout=self._timeout)
            async with self._session.request(method, self.base_url + path,
                                             allow_redirects=False, **kwargs) as resp:
                if not 200 <= resp.status < 300:
                    raise self._http_error(resp.status)
                payload = await resp.json(content_type=None)
        except asyncio.TimeoutError:
            raise RinNetError("请求 RinNET 超时，请稍后重试。") from None
        except aiohttp.ClientError:
            raise RinNetError("RinNET 网络请求失败，请检查服务地址或稍后重试。") from None
        except ValueError:
            raise RinNetError("RinNET 返回数据格式异常。") from None
        if isinstance(payload, dict):
            code = payload.get("code")
            if isinstance(code, (int, str)) and str(code) in ("401", "403"):
                raise self._http_error(int(code))
            if payload.get("success") is False:
                raise RinNetError("RinNET 拒绝了请求，请检查凭证和绑定。")
            return payload.get("data", payload)
        return payload

    @staticmethod
    def _http_error(status):
        if status in (401, 403):
            return RinNetError("RinNET 鉴权失败：登录凭证无效、过期或无访问权限。", status)
        return RinNetError(f"RinNET 接口请求失败（HTTP {status}），请检查绑定或稍后重试。", status)

    async def _authenticate(self, *, refresh):
        if refresh:
            path, body = "/api/auth/refresh", {"refreshToken": self.refresh_token}
        else:
            path, body = "/api/auth/signin", {"username": self.username, "password": self.password}
        data = await self._request("POST", path, json=body)
        token = data.get("accessToken") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise RinNetError("RinNET 未返回有效的登录凭证。")
        self.access_token = token.strip()
        new_refresh = data.get("refreshToken")
        if isinstance(new_refresh, str) and new_refresh.strip():
            self.refresh_token = new_refresh.strip()
        token_type = data.get("tokenType")
        self._token_type = token_type if isinstance(token_type, str) and token_type.isascii() and token_type.isalpha() else "Bearer"

    async def _get(self, path, aime_id, user_token):
        explicit = (user_token or "").strip()
        if not explicit and not self.access_token:
            async with self._auth_lock:
                if not self.access_token:
                    if self.username and self.password:
                        await self._authenticate(refresh=False)
                    elif self.refresh_token:
                        await self._authenticate(refresh=True)
                    else:
                        raise RinNetError("未配置 RinNET 登录凭证，请设置账号和密码或 Access Token。")
        token, revision = explicit or self.access_token, self._refresh_revision
        params = {"aimeId": str(aime_id)}
        try:
            return await self._request("GET", path, params=params,
                                       headers={"Authorization": f"{'Bearer' if explicit else self._token_type} {token}"})
        except RinNetError as exc:
            # 个人 Token 不能拿全局 Refresh Token 续期，否则会切换到另一个账号。
            if explicit or exc.status_code != 401 or not self.refresh_token:
                raise
        async with self._auth_lock:
            if revision == self._refresh_revision:
                self._refresh_failed = True
                try:
                    await self._authenticate(refresh=True)
                    self._refresh_failed = False
                except RinNetError:
                    raise RinNetError("RinNET 登录凭证刷新失败，请重新配置凭证。", 401) from None
                finally:
                    self._refresh_revision += 1
            elif self._refresh_failed:
                raise RinNetError("RinNET 登录凭证刷新失败，请重新配置凭证。", 401)
            token, token_type = self.access_token, self._token_type
        return await self._request("GET", path, params=params, headers={"Authorization": f"{token_type} {token}"})

    @staticmethod
    def _profile(data, game):
        if not isinstance(data, dict):
            raise RinNetError("RinNET 玩家资料格式异常。")
        profile = dict(name=str(data.get("userName") or "未知玩家"), level=data.get("level"))
        if game == "chunithm":
            profile.update(rating=safe_num(data.get("playerRating")) / 100,
                           highest_rating=safe_num(data.get("highestRating")) / 100)
        elif game == "ongeki":
            profile.update(rating=safe_num(data.get("newPlayerRating")) / 1000,
                           highest_rating=safe_num(data.get("newHighestRating")) / 1000,
                           legacy_rating=safe_num(data.get("playerRating")) / 100)
        else:
            profile["rating"] = safe_num(data.get("playerRating"))
        return profile

    @staticmethod
    def _maimai_rows(data, index, is_new):
        if isinstance(data, str):
            entries = []
            for item in data.split(","):
                parts = item.strip().split(":")
                if len(parts) == 4:
                    try:
                        sid, level, version, score = map(int, parts)
                    except ValueError:
                        continue
                    entries.append(dict(musicId=sid, level=level, romVersion=version, score=score))
        elif isinstance(data, list):
            entries = rows(data)
        else:
            raise RinNetError("RinNET 舞萌成绩格式异常。")
        result = []
        for row in entries:
            score = first(row, "score", "achievement", "achievementMax")
            ach = safe_num(score) / 10000 if score is not None else safe_num(row.get("achievements"))
            sid = number_id(first(row, "musicId", "song_id", "id"))
            kind = chart_type(None, sid)
            record = index.enrich(dict(row, song_id=sid, chart_type=kind, is_new=is_new))
            if record is not None:
                rating = maimai_single_rating(record["chart_const"], ach)
                record.update(achievements=ach, rating=rating, dx_rating=rating, source="RIN")
                result.append(record)
        return result

    async def _game_maimai(self, uid, catalog):
        path = "/Maimai2Servlet"
        payload = {"userId": uid}
        data = await self._game_post(f"{path}/GetUserRatingApi", payload)
        rating = data.get("userRating")
        if not isinstance(rating, dict):
            raise RinNetError("RinNET 舞萌成绩格式异常。")
        old, new = rows(rating.get("ratingList")), rows(rating.get("newRatingList"))
        total = safe_num(rating.get("rating"))
        try:
            user = (await self._game_post(f"{path}/GetUserDataApi", payload)).get("userData")
            if not isinstance(user, dict) or not user:
                raise RinNetError("RinNET 未返回舞萌玩家资料。")
        except RinNetError:
            if not old and not new and total == 0:
                raise RinNetError("该卡号在 RinNET 暂无舞萌 DX 游玩记录。") from None
            user = {"playerRating": total}
        index = BoardCatalog(catalog, "maimai", prefer_game_ids=True)
        return dict(profile=self._profile(user, "maimai"), b35=self._maimai_rows(old, index, False),
                    b15=self._maimai_rows(new, index, True))

    async def fetch_maimai(self, aime_id, catalog=None, user_token=None):
        if self.protocol == "game":
            return await self._game_maimai(await self._resolve_user_id(aime_id), catalog)

        async def get(part):
            return await self._get(f"/api/game/maimai2/{part}", aime_id, user_token)

        profile, old, new = await asyncio.gather(get("profile"), get("rating"), get("new_rating"))
        index = BoardCatalog(catalog, "maimai")
        return dict(profile=self._profile(profile, "maimai"), b35=self._maimai_rows(old, index, False),
                    b15=self._maimai_rows(new, index, True))

    @staticmethod
    def _chuni_groups(data):
        if isinstance(data, list):
            return rows(data), [], []
        keys = ("best", "top", "bests", "new", "new_bests", "selections", "selection_bests")
        if not isinstance(data, dict) or not any(isinstance(data.get(k), list) for k in keys):
            raise RinNetError("RinNET 中二成绩格式异常。")
        return tuple([row for key in group for row in rows(data.get(key))] for group in
                     (keys[:3], keys[3:5], keys[5:]))

    async def _game_chunithm(self, uid, catalog):
        data = await self._game_post(f"{_CHUNI_PATH}/GetUserDataApi", {"userId": str(uid)})
        user = data.get("userData")
        if not user:
            raise RinNetError("该卡号在 RinNET 暂无中二节奏游玩记录。")
        profile = self._profile(user, "chunithm")
        index = BoardCatalog(catalog, "chunithm", prefer_game_ids=True)
        records = []
        async for page in self._game_music_pages(_CHUNI_PATH, uid, max_count=300, max_pages=50, stringify=True):
            for row in page:
                score = int(safe_num(row.get("scoreMax")))
                if score <= 0:
                    continue
                record = index.enrich(row)  # BoardCatalog 排除 World's End 与无效难度。
                if record is None:
                    continue
                is_ajc = score == 1010000 or _wire_flag(row.get("isAllJusticeCritical"))
                is_aj = is_ajc or _wire_flag(row.get("isAllJustice"))
                is_fc = is_aj or _wire_flag(row.get("isFullCombo"))
                full_combo = "alljusticecritical" if is_ajc else "alljustice" if is_aj else "fullcombo" if is_fc else ""
                record.update(score=score, rating=chunithm_single_rating(record["chart_const"], score), source="RIN",
                              is_clear=_wire_flag(row.get("isSuccess")), is_aj=is_aj, is_ajc=is_ajc,
                              is_fc=is_fc, full_combo=full_combo, full_chain=int(safe_num(row.get("fullChain"))))
                records.append(record)
        records.sort(key=lambda r: (r["rating"], r["score"]), reverse=True)
        return dict(profile=profile, bests=records, new_bests=[], selections=[], all_records=records)

    async def fetch_chunithm(self, aime_id, catalog=None, user_token=None):
        if self.protocol == "game":
            return await self._game_chunithm(await self._resolve_user_id(aime_id), catalog)

        async def get(part):
            return await self._get(f"/api/game/chuni/v2/{part}", aime_id, user_token)

        async def rating_groups():
            try:
                return self._chuni_groups(await get("verse-rating"))
            except RinNetError as exc:
                if exc.status_code in (401, 403):
                    raise
                return self._chuni_groups(await get("rating"))

        profile, groups = await asyncio.gather(get("profile"), rating_groups())
        index = BoardCatalog(catalog, "chunithm")
        result = dict(profile=self._profile(profile, "chunithm"))
        for key, group in zip(("bests", "new_bests", "selections"), groups):
            records = []
            for row in group:
                base = safe_num(row.get("ratingBase"))
                # 兼容实际小数和以整数传输的定数。
                base = base / 100 if base >= 1000 else base / 10 if base >= 30 else base
                record = index.enrich(dict(row, level_value=base), prefer_source_const=True)
                if record is not None:
                    score = int(safe_num(record.get("score")))
                    rating = chunithm_single_rating(record["chart_const"], score)
                    record.update(score=score, rating=rating, source="RIN")
                    records.append(record)
            result[key] = records
        return result

    @staticmethod
    def _ongeki_rows(group, index, is_new, *, game_protocol=False):
        for row in rows(group):
            info = row.get("musicInfo")
            info = info if isinstance(info, dict) else {}
            record = index.enrich(dict(row, title=first(info, "name", "musicName", default=row.get("musicName")),
                                       artist=first(info, "artist", "artistName", default=row.get("artistName"))))
            if record is None:
                continue
            const = record["chart_const"]
            ts = int(safe_num(row.get("techScoreMax")))
            plat = int(safe_num(row.get("platinumScoreMax")))
            star = row.get("platinumScoreStar")
            if game_protocol:
                is_new = str(record.get("version") or "").strip().casefold() == "re:fresh"
                # clearStatus 是过关状态，不是 clearMarkType：普通 Clear 不给 FC 奖励。
                is_ab = _wire_flag(row.get("isAllBreake")) or _wire_flag(row.get("isAllBreak"))
                is_fb = _wire_flag(row.get("isFullBell"))
                is_fc = is_ab or _wire_flag(row.get("isFullCombo"))
                mark = (3 if is_fb and ts == 1010000 else 2) if is_ab else int(is_fc)
            else:
                mark = int(safe_num(row.get("clearMarkType")))
                is_ab = bool(row.get("isAllBreak") or row.get("isAllBreake") or mark >= 2)
                is_fb = bool(row.get("isFullBell"))
                is_fc = bool(row.get("isFullCombo") or is_ab or mark == 1)
            is_lunatic = record["difficulty"] == 4
            is_ab_plus = mark == 3 or (is_ab and is_fb and ts == 1010000)
            tech = calc_ongeki_tech_rating(ts, const, is_fc, is_ab, is_fb, is_new, mark)
            # 白金分单物量上限为 2；无物量时仍可使用服务端给出的星级。
            max_plat = int(safe_num(record.get("max_plat_score"))) or int(safe_num(record["notes_total"])) * 2
            stars, p_rating = calc_ongeki_plat_rating(
                plat, max_plat, const, is_lunatic, int(safe_num(star)) if star is not None else None,
            )
            combo = "AB+" if is_ab_plus else "AB" if is_ab else "FC" if is_fc else ""
            marks = [label for label in (combo, "FB" if is_fb else "", f"★{stars}" if stars else "") if label]
            record.update(source="RIN", score=ts, tech_score=ts, tech_rating=tech, rating=tech,
                          platinum_score=plat, platinum_stars=stars, stars=stars, plat_rating=p_rating,
                          is_lunatic=is_lunatic, is_new=is_new, clear_mark_type=mark, marks=marks,
                          is_fc=is_fc, is_ab=is_ab, is_ab_plus=is_ab_plus, is_fb=is_fb)
            yield record

    @staticmethod
    def _ongeki_board(profile, old, new, platinum):
        b50 = sorted(old, key=lambda r: r["tech_rating"], reverse=True)[:50]
        n10 = sorted(new, key=lambda r: r["tech_rating"], reverse=True)[:10]
        p50 = sorted((r for r in platinum if not r["is_lunatic"]), key=lambda r: r["plat_rating"], reverse=True)[:50]
        totals = aggregate_ongeki_b110([r["tech_rating"] for r in b50], [r["tech_rating"] for r in n10],
                                      [r["plat_rating"] for r in p50])
        return dict(profile=profile, b50=b50, n10=n10, p50=p50, **totals)

    async def _game_ongeki(self, uid, catalog):
        path = "/OngekiServlet"
        user = (await self._game_post(f"{path}/GetUserDataApi", {"userId": uid})).get("userData")
        if user is None:
            raise RinNetError("该卡号在 RinNET 暂无音击游玩记录。")
        profile = self._profile(user, "ongeki")
        index = BoardCatalog(catalog, "ongeki", prefer_game_ids=True)
        tech_best, plat_best = {}, {}
        async for page in self._game_music_pages(path, uid, max_count=50, max_pages=100):
            for record in self._ongeki_rows(page, index, False, game_protocol=True):
                sid = record["song_id"]
                key = (sid if sid is not None else (record["norm_title"], record["artist"]), record["difficulty"])
                # 技术分与白金分的最佳成绩可能来自不同页，分别保留整条最佳记录。
                for best, rating, score in ((tech_best, "tech_rating", "tech_score"),
                                            (plat_best, "plat_rating", "platinum_score")):
                    previous = best.get(key)
                    if previous is None or (record[rating], record[score]) > (previous[rating], previous[score]):
                        best[key] = record
        # 与 Portal 一致，Lunatic 可进技术分池，仅白金池排除。
        return self._ongeki_board(profile, (r for r in tech_best.values() if not r["is_new"]),
                                  (r for r in tech_best.values() if r["is_new"]), plat_best.values())

    async def fetch_ongeki(self, aime_id, catalog=None, user_token=None):
        if self.protocol == "game":
            return await self._game_ongeki(await self._resolve_user_id(aime_id), catalog)

        async def get(part):
            return await self._get(f"/api/game/ongeki/{part}", aime_id, user_token)

        profile, data = await asyncio.gather(get("profile"), get("newRating"))
        if not isinstance(data, dict) or not any(isinstance(data.get(k), list) for k in ("old50", "new10", "pScore")):
            raise RinNetError("RinNET 音击成绩格式异常。")
        index = BoardCatalog(catalog, "ongeki")
        return self._ongeki_board(self._profile(profile, "ongeki"),
                                  self._ongeki_rows(data.get("old50"), index, False),
                                  self._ongeki_rows(data.get("new10"), index, True),
                                  self._ongeki_rows(data.get("pScore"), index, False))
