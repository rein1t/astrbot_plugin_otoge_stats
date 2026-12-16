import asyncio
import json
import struct
import zlib
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

from core._aime_aes import AES128ECB
import aiohttp
from aiohttp import web

from core.binds import RinBindStore
from core.board_records import BoardCatalog
from core.board_render import _marks
from core.cache import ChumaiCache
from core.lxns_client import MIRROR_URLS, SEGA_TACHI_SOURCES, URLS
from core.merge import BoardQueryError, query_chunithm_board, query_maimai_board, query_ongeki_board
from core.parsers import _arcade_song, apply_tachi_sega_ids, compact_tachi_sega_ids
from core.rating import aggregate_ongeki_b110, calc_ongeki_plat_rating, calc_ongeki_tech_rating, floor_n
from core.rinnet_client import RinNetClient, RinNetError


class BindTests(unittest.TestCase):
    def test_lifecycle(self):
        with TemporaryDirectory() as root:
            store = RinBindStore(Path(root))
            self.assertIsNone(store.get("用户"))
            self.assertEqual(store.get_card_id("用户"), "")
            self.assertFalse(store.unbind("用户"))
            for raw in ("-", "-7", "  -7", "12a", "１２３", "0", "00-00", "1" * 21, "4294967296"):
                with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "卡号格式无效"):
                    store.bind("用户", raw)
            self.assertEqual(store.normalize_card_id("0" * 19 + "1"), "0" * 19 + "1")
            self.assertEqual(store.normalize_card_id("4294967295"), "4294967295")
            store.set_user_tokens("用户", "personal", "refresh")
            store.bind("用户", " 00 12-345 ", "12-345")
            reopened = RinBindStore(Path(root))
            record = reopened.get("用户")
            self.assertEqual(reopened.get_card_id("用户"), "0012345")
            self.assertEqual(record, dict(card_id="0012345", ext_id="12345",
                                          access_token="personal", refresh_token="refresh"))
            with reopened.path.open(encoding="utf-8") as fp:
                self.assertEqual(json.load(fp), {"用户": record})
            self.assertEqual(list(Path(root).iterdir()), [reopened.path])
            self.assertTrue(reopened.unbind("用户"))
            self.assertIsNone(store.get("用户"))


class RatingTests(unittest.TestCase):
    def test_tech_boundaries_and_truncation(self):
        for score, expected in ((969999, 12.499), (970000, 12.5), (990000, 13.35), (1000000, 13.95),
                                (1007500, 14.55), (1010000, 14.8)):
            with self.subTest(score=score):
                self.assertEqual(calc_ongeki_tech_rating(score, 12.5), expected)
        self.assertEqual(calc_ongeki_tech_rating(1010000, 12.5, is_ab=True, is_fb=True), 15.2)
        self.assertEqual(calc_ongeki_tech_rating(1010000, 12.5, clear_mark_type=3), 15.15)
        self.assertEqual(calc_ongeki_tech_rating(990065, 12.5, clear_mark_type=1), 13.453)
        self.assertEqual(calc_ongeki_tech_rating(990065, 12.5, is_fc=True, is_new_song=True), 13.45)
        self.assertEqual(floor_n(1.005, 3), 1.005)
        self.assertEqual(floor_n(-1.001, 2), -1.01)

    def test_tech_lower_segments_and_clamp(self):
        cases = ((499999, 0), (500000, 0), (650000, 3.25), (799999, 6.499), (800000, 6.5),
                 (870000, 7.9), (899999, 8.499), (900000, 8.5), (935000, 10.5), (968000, 12.385))
        for score, expected in cases:
            with self.subTest(score=score):
                self.assertEqual(calc_ongeki_tech_rating(score, 12.5), expected)
        self.assertEqual(calc_ongeki_tech_rating(968000, 12.5, is_new_song=True), 12.38)
        self.assertEqual(calc_ongeki_tech_rating(900000, 1), 0)
        self.assertEqual(calc_ongeki_tech_rating(499999, 12.5, is_fb=True), 0)
        self.assertEqual(calc_ongeki_tech_rating(950000, 0), 0)

    def test_platinum_and_b110(self):
        self.assertEqual(calc_ongeki_plat_rating(0, 0, 14, stars_override=99), (5, .980))
        self.assertEqual(calc_ongeki_plat_rating(98, 100, 12.5), (5, .781))
        self.assertEqual(calc_ongeki_plat_rating(94, 100, 12.5), (1, .156))
        self.assertEqual(calc_ongeki_plat_rating(939, 1000, 12.5), (0, 0))
        self.assertEqual(calc_ongeki_plat_rating(98, 100, 12.5, is_lunatic=True), (0, 0))
        self.assertEqual(calc_ongeki_plat_rating(999, 0, 12.5), (0, 0))
        self.assertEqual(aggregate_ongeki_b110([1] + [17.5] * 50, [17.5] * 11, [1.] * 50),
                         dict(b50_part=17.5, n10_part=3.5, p50_part=1., total_rating=22.))
        self.assertEqual(aggregate_ongeki_b110([.1] * 50, [.1] * 10, [.1] * 50)["total_rating"], .22)


class MockSession:
    def __init__(self, handler):
        self.calls = []
        self.handler = handler
        self.close = AsyncMock()

    @asynccontextmanager
    async def request(self, method, url, **kwargs):
        path = url.removeprefix("https://mock.invalid")
        self.calls.append((method, path, kwargs))
        await asyncio.sleep(0)
        status, data = self.handler(method, path, kwargs)
        yield Mock(status=status, json=AsyncMock(return_value=data))


def song(sid, title, const, *, diff=3, kind="standard", is_new=False, notes=None):
    return dict(id=sid, title=title, is_new=is_new, image_name=f"{sid}.png", artist="Composer",
                charts=[dict(difficulty=diff, jp_constant=const, type=kind, notes_total=notes)])


class RinTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_refresh_maimai(self):
        def handle(method, path, req):
            self.assertFalse(req["allow_redirects"])
            if method == "POST":
                if path == "/api/auth/signin":
                    self.assertEqual(req["json"], dict(username="login", password="pw"))
                    return 200, {"data": dict(accessToken="expired", refreshToken="rt", tokenType="JWT")}
                self.assertEqual(path, "/api/auth/refresh")
                self.assertEqual(req["json"], {"refreshToken": "rt"})
                return 200, {"accessToken": "valid", "refreshToken": "rotated"}
            self.assertEqual(req["params"], {"aimeId": "00123"})
            auth = req["headers"]["Authorization"]
            if auth == "JWT expired":
                return 401, {"message": "secret"}
            self.assertEqual(auth, "Bearer valid")
            values = {"profile": {"userName": "玩家"}, "rating": "42:3:23500:1005000,oops",
                      "new_rating": [{"musicId": 10043, "level": 4, "score": 999999}]}
            self.assertTrue(path.startswith("/api/game/maimai2/"))
            return 200, {"data": values[path.split("/")[-1]]}

        catalog = {"maimai": [song(42, "Standard song", 14), song(43, "Deluxe song", 14.5, diff=4,
                                                                  kind="dx", is_new=True)]}
        session = MockSession(handle)
        client = RinNetClient("https://mock.invalid/", protocol="portal", username="login", password="pw", session=session)
        board = await client.fetch_maimai("00123", catalog)
        self.assertEqual(board["profile"]["name"], "玩家")
        self.assertEqual([path for method, path, _ in session.calls if method == "POST"],
                         ["/api/auth/signin", "/api/auth/refresh"])
        self.assertEqual(len([c for c in session.calls if c[0] == "GET"]), 6)
        sd, dx = board["b35"][0], board["b15"][0]
        self.assertEqual((sd["chart_type"], sd["achievements"], sd["rating"], sd["image_name"]),
                         ("standard", 100.5, 315, "42.png"))
        self.assertEqual((dx["chart_type"], dx["achievements"], dx["difficulty_name"], dx["title"]),
                         ("dx", 99.9999, "Re:Master", "Deluxe song"))
        self.assertEqual(client.refresh_token, "rotated")
        await client.close()
        session.close.assert_not_called()

    async def test_credential_errors_and_user_token_isolation(self):
        session = MockSession(lambda *_: (403, {"message": "DO_NOT_LEAK"}))
        client = RinNetClient("https://mock.invalid", protocol="portal", session=session)
        with self.assertRaisesRegex(RinNetError, "未配置"):
            await client.fetch_maimai(1)
        self.assertFalse(session.calls)
        client.access_token = "global"
        client.refresh_token = "global-refresh"
        with self.assertRaisesRegex(RinNetError, "鉴权失败") as error:
            await client.fetch_chunithm(1, user_token="explicit")
        self.assertNotIn("DO_NOT_LEAK", str(error.exception))
        self.assertEqual({c[2]["headers"]["Authorization"] for c in session.calls}, {"Bearer explicit"})
        self.assertEqual({c[1].split("/")[-1] for c in session.calls}, {"profile", "verse-rating"})

    async def test_after_refresh_only_one_retry(self):
        def handle(method, path, req):
            if method == "POST":
                return 200, dict(accessToken="still-invalid")
            return 401, {"message": "private JWT"}
        session = MockSession(handle)
        client = RinNetClient("https://mock.invalid", protocol="portal", access_token="old", refresh_token="rt", session=session)
        with self.assertRaisesRegex(RinNetError, "鉴权失败"):
            await client.fetch_maimai(1)
        self.assertEqual(len([c for c in session.calls if c[0] == "POST"]), 1)
        self.assertEqual(len([c for c in session.calls if c[0] == "GET"]), 6)

    async def test_failed_refresh_is_shared(self):
        session = MockSession(lambda *_: (401, {"message": "private JWT"}))
        client = RinNetClient("https://mock.invalid", protocol="portal", access_token="old", refresh_token="rt", session=session)
        results = await asyncio.gather(*(client.fetch_ongeki(1) for _ in range(3)), return_exceptions=True)
        self.assertTrue(all(isinstance(e, RinNetError) and "刷新失败" in str(e) for e in results))
        self.assertEqual(len([c for c in session.calls if c[0] == "POST"]), 1)

    async def test_chunithm_verse_and_fallback(self):
        def entry(sid, diff):
            return dict(musicId=sid, musicName=f"曲{sid}", artistName="A", level=diff,
                        score=1009000, ratingBase=1420, rating=99)

        for fallback in (False, True):
            def handle(method, path, req):
                self.assertTrue(path.startswith("/api/game/chuni/v2/"))
                if path.endswith("profile"):
                    return 200, dict(userName="中二", level=3, playerRating=1550, highestRating=1655)
                if path.endswith("verse-rating"):
                    return (404, {}) if fallback else (200, {"data": dict(best=[entry(1, 3), entry(9, 5)],
                                                                           top=[entry(2, 3)], new=[entry(3, 4)])})
                self.assertTrue(fallback)
                return 200, {"data": [entry(4, 3), entry(9, 5)]}
            with self.subTest(fallback=fallback):
                session = MockSession(handle)
                client = RinNetClient("https://mock.invalid", protocol="portal", access_token="ok", session=session)
                board = await client.fetch_chunithm(1)
                self.assertEqual(board["profile"], dict(name="中二", level=3, rating=15.5, highest_rating=16.55))
                self.assertEqual([r["song_id"] for r in board["bests"]], [4] if fallback else [1, 2])
                self.assertEqual([r["song_id"] for r in board["new_bests"]], [] if fallback else [3])
                self.assertEqual(board["bests"][0]["rating"], 16.35)
                merged = await query_chunithm_board("rin", "qq", "1", None, client, {})
                self.assertEqual([r["song_id"] for r in merged["b30"]], [4] if fallback else [1, 2])
                self.assertEqual([r["song_id"] for r in merged["n20"]], [] if fallback else [3])

    async def test_chunithm_portal_rating_base_beats_cn_fallback(self):
        def handle(method, path, req):
            data = {"userName": "JP"} if path.endswith("profile") else {
                "new": [dict(musicId=7, level=3, score=1009000, ratingBase=1500)],
            }
            return 200, {"data": data}

        entry = song(7, "New Song", None)
        entry["charts"][0]["level_value"] = 13.0
        client = RinNetClient("https://mock.invalid", protocol="portal", access_token="ok",
                              session=MockSession(handle))
        board = await query_chunithm_board("rin", "qq", "7", None, client, {"chunithm": [entry]})
        self.assertEqual(board["b30"], [])
        self.assertEqual((board["n20"][0]["chart_const"], board["n20_avg"], board["total_rating"]),
                         (15.0, 17.15, 0.34))

    async def test_ongeki_b110(self):
        mare = dict(musicId=999, musicInfo={"name": "Mare Maris"}, level=3, techScoreMax=1010000,
                    isAllBreake=True, isFullBell=True, platinumScoreStar=5)
        lunatic = dict(musicId=2, level=10, techScoreMax=1010000, platinumScoreStar=5, clearMarkType=3)
        unstarred = dict(musicId=3, level=3, techScoreMax=1000000, platinumScoreMax=1800)
        with_notes = dict(musicId=4, level=3, platinumScoreMax=1960)
        catalog = {"ongeki": [song(1, "Mare Maris", 12.5), song(2, "Lunatic", 15, diff=4),
                              song(3, "No notes", 14), song(4, "Notes", 14, notes=1000)]}

        def handle(method, path, req):
            self.assertEqual(req["headers"]["Authorization"], "Bearer user")
            if path == "/api/game/ongeki/profile":
                return 200, dict(userName="音击", level=1, newPlayerRating=18001,
                                 newHighestRating=18002, playerRating=1400)
            self.assertEqual(path, "/api/game/ongeki/newRating")
            return 200, {"data": dict(old50=[mare, lunatic], new10=[unstarred],
                                       pScore=[lunatic, dict(lunatic, level=4), mare, unstarred, with_notes])}

        client = RinNetClient("https://mock.invalid", protocol="portal", session=MockSession(handle))
        board = await query_ongeki_board(1, client, catalog, "user")
        self.assertEqual(board["profile"], dict(name="音击", level=1, rating=18.001,
                                               highest_rating=18.002, legacy_rating=14))
        rating = board["b50"][1]
        self.assertEqual((rating["tech_rating"], rating["marks"], rating["image_name"]),
                         (15.2, ["AB+", "FB", "★5"], "1.png"))
        self.assertEqual(board["b50"][0]["difficulty_name"], "Lunatic")
        self.assertEqual([r["plat_rating"] for r in board["p50"]], [.980, .781, 0])
        self.assertEqual(board["p50"][0]["notes_total"], 1000)
        self.assertEqual((board["b50_part"], board["n10_part"], board["p50_part"], board["total_rating"]),
                         (.657, .309, .035, 1.001))


class AimeCodecTests(unittest.TestCase):
    def test_fips_197_aes128(self):
        aes = AES128ECB(bytes.fromhex("000102030405060708090a0b0c0d0e0f"))
        plain = bytes.fromhex("00112233445566778899aabbccddeeff")
        cipher = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")
        self.assertEqual(aes.encrypt(plain * 2), cipher * 2)
        self.assertEqual(aes.decrypt(cipher * 2), plain * 2)
        for operation in (aes.encrypt, aes.decrypt):
            with self.assertRaises(ValueError):
                operation(b"not aligned")


class AimeDBTests(unittest.IsolatedAsyncioTestCase):
    # Synthetic values for the offline transport fixture.
    _card = "00000000000987654321"
    _aes = AES128ECB(b"Copyright(C)SEGA")

    def _exchange(self, *, uid=7, status=1, magic=0xA13E, length=304, truncate=False):
        data = bytearray(304)
        struct.pack_into("<5H", data, 0, magic, 0x3087, 0, length, status)
        struct.pack_into("<I", data, 32, uid)
        wire = self._aes.encrypt(data)
        reader = asyncio.StreamReader()
        reader.feed_data(wire[:32] if truncate else wire)
        reader.feed_eof()
        return reader, Mock(drain=AsyncMock(), wait_closed=AsyncMock())

    async def test_lookup_fallback_normalization_and_concurrent_cache(self):
        first, second = self._exchange(status=0), self._exchange()
        client = RinNetClient("http://mock.invalid:8080/", aimedb_port=12345)
        with patch("core.rinnet_client.asyncio.open_connection", side_effect=[first, second]) as connect:
            ids = await asyncio.gather(client._resolve_user_id(self._card),
                                       client._resolve_user_id("00-98765 4321"))
            self.assertEqual(ids, [7, 7])
            self.assertEqual(await client._resolve_user_id(self._card), 7)
        self.assertEqual(connect.await_count, 2)
        for call, cmd, (_, writer) in zip(connect.await_args_list, (0xF, 4), (first, second)):
            self.assertEqual(call.args, ("mock.invalid", 12345))
            encrypted, = writer.write.call_args.args
            self.assertEqual(len(encrypted), 48)
            packet = self._aes.decrypt(encrypted)
            magic, version, command, length, status, game, serial, route = struct.unpack_from("<HHHHH4sI11s", packet)
            self.assertEqual((magic, version, command, length, status, game, serial),
                             (0xA13E, 0x3087, cmd, 48, 0, b"SDEZ", 123))
            self.assertEqual(route.decode(), "A63E01A8888")  # Fixed protocol identifier.
            self.assertEqual(packet[32:], bytes.fromhex(self._card) + bytes(6))
            writer.close.assert_called_once()
            writer.wait_closed.assert_awaited_once_with()

    async def test_unregistered_is_not_cached(self):
        client = RinNetClient("http://mock.invalid")
        exchanges = [self._exchange(status=0) if i % 2 == 0 else self._exchange(uid=0) for i in range(4)]
        with patch("core.rinnet_client.asyncio.open_connection", side_effect=exchanges) as connect:
            for _ in range(2):
                with self.assertRaisesRegex(RinNetError, "尚未.*注册"):
                    await client._resolve_user_id(self._card)
        self.assertEqual(connect.await_count, 4)

    async def test_short_extid_never_connects(self):
        client = RinNetClient("https://mock.invalid")
        with patch("core.rinnet_client.asyncio.open_connection") as connect:
            self.assertEqual(await client._resolve_user_id(" 00-07 "), 7)
            self.assertEqual(await client._resolve_user_id(0xFFFFFFFF), 0xFFFFFFFF)
            for invalid in ("abc", "-7", "  -7", "0", "00-00", "4294967296", "1" * 21):
                with self.subTest(invalid=invalid), self.assertRaises(RinNetError):
                    await client._resolve_user_id(invalid)
            connect.assert_not_awaited()

    async def test_bad_framing_and_truncated_response(self):
        client = RinNetClient("http://mock.invalid")
        for params, message in ((dict(magic=0), "格式异常"), (dict(length=4097), "格式异常"),
                                (dict(length=34), "格式异常"), (dict(length=32), "缺少用户"),
                                (dict(truncate=True), "连接失败")):
            with self.subTest(params=params):
                v2, v1 = self._exchange(**params), self._exchange(**params)
                with patch("core.rinnet_client.asyncio.open_connection", side_effect=[v2, v1]):
                    with self.assertRaisesRegex(RinNetError, message):
                        await client._resolve_user_id(self._card)
                for _, writer in (v2, v1):
                    writer.close.assert_called_once()
                    writer.wait_closed.assert_awaited_once_with()

    async def test_close_errors_do_not_mask_protocol_error(self):
        client = RinNetClient("http://mock.invalid")
        for error in (OSError(), asyncio.TimeoutError()):
            reader, writer = self._exchange(magic=0)
            writer.wait_closed.side_effect = error
            with patch("core.rinnet_client.asyncio.open_connection", return_value=(reader, writer)):
                with self.assertRaisesRegex(RinNetError, "格式异常"):
                    await client._aime_lookup("mock.invalid", self._card, 0xF)
            writer.wait_closed.assert_awaited_once_with()

    async def test_cancellation_during_lookup_and_teardown_propagates(self):
        client = RinNetClient("http://mock.invalid")
        for cancel_during_close in (False, True):
            with self.subTest(cancel_during_close=cancel_during_close):
                waiting = asyncio.Event()
                async def stall(*_):
                    waiting.set()
                    await asyncio.Future()

                reader, writer = self._exchange()
                if cancel_during_close:
                    writer.wait_closed.side_effect = stall
                else:
                    reader = Mock(readexactly=AsyncMock(side_effect=stall))
                with patch("core.rinnet_client.asyncio.open_connection", return_value=(reader, writer)):
                    task = asyncio.create_task(client._aime_lookup("mock.invalid", self._card, 0xF))
                    await asyncio.wait_for(waiting.wait(), timeout=2)
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                writer.close.assert_called_once_with()
                writer.wait_closed.assert_awaited_once_with()


class GameSession:
    def __init__(self, case, handler):
        self.case, self.handler = case, handler
        self.calls = []

    @asynccontextmanager
    async def request(self, method, url, **kwargs):
        self.case.assertEqual(method, "POST")
        self.case.assertFalse(kwargs["allow_redirects"])
        self.case.assertFalse(kwargs["auto_decompress"])
        self.case.assertEqual(kwargs["headers"], {"Content-Type": "application/json", "Content-Encoding": "deflate"})
        path = url.split("mock.invalid", 1)[1]
        payload = json.loads(zlib.decompress(kwargs["data"]))
        self.calls.append((path, payload))
        status, body, compressed = self.handler(path, payload)
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        yield Mock(status=status, read=AsyncMock(return_value=zlib.compress(body) if compressed else body))


def music_page(details, next_index):
    return dict(userMusicList=[dict(length=len(details), userMusicDetailList=details)], nextIndex=next_index)


class GameProtocolTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _client(session, base_url="http://mock.invalid", **kwargs):
        client = RinNetClient(base_url, **kwargs)
        client._game_session = session  # Stub the isolated transport, not the caller's Portal session.
        return client

    async def test_maimai_success_and_no_profile_fallback(self):
        catalog = {"maimai": [song(42, "Old", 14), song(43, "New DX", 14.5, kind="dx")]}
        groups = dict(rating=9876, ratingList=[dict(musicId=42, level=3, romVersion=23000, achievement=1005000)],
                      newRatingList=[dict(musicId=10043, level=3, romVersion=24000, achievement=1000000)])
        for status in (200, 500):
            def handle(path, payload):
                self.assertEqual(payload, {"userId": 7})
                if path == "/Maimai2Servlet/GetUserRatingApi":
                    return 200, dict(userId=7, userRating=groups), True
                self.assertEqual(path, "/Maimai2Servlet/GetUserDataApi")
                return status, {"userData": dict(userName="舞萌", playerRating=9999)}, False

            with self.subTest(status=status):
                session = GameSession(self, handle)
                client = self._client(session, username="ignored", password="ignored",
                                      access_token="ignored", refresh_token="ignored")
                board = await client.fetch_maimai("7", catalog, user_token="also ignored")
                self.assertEqual(board["profile"], dict(name="舞萌", level=None, rating=9999) if status == 200
                                 else dict(name="未知玩家", level=None, rating=9876))
                self.assertEqual((board["b35"][0]["achievements"], board["b35"][0]["rating"]), (100.5, 315))
                self.assertEqual((board["b15"][0]["chart_type"], board["b15"][0]["title"]), ("dx", "New DX"))

    async def test_maimai_empty_with_and_without_profile(self):
        for status in (200, 500):
            def handle(path, _):
                if path.endswith("GetUserRatingApi"):
                    return 200, {"userRating": dict(rating=0, ratingList=[], newRatingList=[])}, True
                self.assertEqual(path, "/Maimai2Servlet/GetUserDataApi")
                return status, {"userData": {"userName": "新玩家"}}, False

            session = GameSession(self, handle)
            client = self._client(session)
            self.assertTrue(client.has_credentials())
            if status == 500:
                with self.assertRaisesRegex(RinNetError, "暂无舞萌 DX 游玩记录"):
                    await client.fetch_maimai(7)
            else:
                # 默认多服查询无 JWT 也会将 RinNET 纳入；允许资料存在但榜单为空。
                lx = Mock(fetch_maimai_profile=AsyncMock(return_value=({}, {})),
                          fetch_df_maimai_profile=AsyncMock(return_value=({}, {})))
                result = await query_maimai_board("all", "mock-user", "7", lx, client, {})
                self.assertEqual(result["sources"], ["LX", "DF", "RIN"])
                self.assertEqual((result["b35"], result["b15"]), ([], []))

    async def test_chunithm_pagination_full_records_and_b30(self):
        base = "/ChusanServlet/2.50/A63E01A8888/ChuniServlet"
        catalog = {"chunithm": [song(i, f"Song {i}", 14) for i in range(1, 34)]}

        def entry(i, score=1009000, **extra):
            return dict(dict(musicId=str(i), level="3", scoreMax=str(score), isSuccess="true",
                             isFullCombo="false", isAllJustice="false", fullChain="0"), **extra)

        def handle(path, payload):
            self.assertTrue(all(isinstance(val, str) for val in payload.values()))
            self.assertEqual(payload["userId"], "7")
            if path == base + "/GetUserDataApi":
                self.assertEqual(payload, {"userId": "7"})
                return 200, {"userData": dict(userName="中二", playerRating="1590", highestRating="1620")}, True
            self.assertEqual(path, base + "/GetUserMusicApi")
            self.assertEqual(payload["maxCount"], "300")
            if payload["nextIndex"] == "0":
                return 200, music_page([entry(i, isFullCombo="true" if i == 1 else "false") for i in range(1, 31)], "30"), True
            self.assertEqual(payload["nextIndex"], "30")
            details = [entry(31, 1009010, isAllJustice="true", fullChain="2"), entry(32, 1010000),
                       entry(33, 1009001, isSuccess="false"), entry(34, level="5"),
                       entry(35, level="invalid"), entry(36, 0)]
            return 200, music_page(details, "30"), False  # Stalled cursor must stop.

        session = GameSession(self, handle)
        client = self._client(session)
        board = await client.fetch_chunithm(7, catalog)
        self.assertEqual((board["profile"]["rating"], board["profile"]["highest_rating"]), (15.9, 16.2))
        self.assertEqual(board["bests"], board["all_records"])
        self.assertEqual(len(board["all_records"]), 33)
        self.assertEqual((board["new_bests"], board["selections"]), ([], []))
        ajc, aj, regular = board["bests"][:3]
        self.assertEqual([r["song_id"] for r in (ajc, aj, regular)], [32, 31, 33])
        self.assertEqual((aj["rating"], aj["title"], aj["is_fc"], aj["is_aj"], aj["is_ajc"], aj["full_chain"]),
                         (16.15, "Song 31", True, True, False, 2))
        self.assertTrue(ajc["is_ajc"])
        self.assertFalse(regular["is_clear"])
        self.assertFalse(regular["is_fc"])
        self.assertEqual(len(session.calls), 3)
        merged = await query_chunithm_board("rin", "mock-user", "7", None, client, catalog)
        self.assertEqual(len(merged["b30"]), 30)
        leaders = merged["b30"][:4]
        self.assertEqual([r["song_id"] for r in leaders], [32, 31, 33, 1])
        self.assertEqual([_marks("chunithm", row) for row in leaders], [("AJC",), ("AJ",), (), ("FC",)])
        self.assertEqual(leaders[1]["full_chain"], 2)
        self.assertEqual(merged["n20"], [])
        # 游戏直连不截断 bests：第二页的最新版本曲可分入新歌榜。
        catalog["chunithm"][-1]["version"] = "JP Latest"
        catalog["versions"] = {"chunithm": [{"version": "JP Latest"}]}
        merged = await query_chunithm_board("rin", "mock-user", "7", None, client, catalog)
        self.assertEqual([r["song_id"] for r in merged["n20"]], [33])
        self.assertEqual(len(merged["b30"]), 30)
        self.assertNotIn(33, [r["song_id"] for r in merged["b30"]])

    async def test_chunithm_game_canonical_id_survives_merge_collision(self):
        def handle(path, payload):
            if path.endswith("GetUserDataApi"):
                return 200, {"userData": {"userName": "JP"}}, True
            self.assertTrue(path.endswith("GetUserMusicApi"))
            entry = {"musicId": "7", "level": "3", "scoreMax": "1009000"}
            return 200, music_page([entry], "-1"), True

        catalog = {
            "chunithm": [dict(song(7, "Same", 13), version="Old"),
                         dict(song(70, "Same", 15), in_game_id=7, version="Latest")],
            "versions": {"chunithm": [{"version": "Old"}, {"version": "Latest"}]},
        }
        client = self._client(GameSession(self, handle))
        board = await query_chunithm_board("rin", "qq", "7", None, client, catalog)
        self.assertEqual(board["b30"], [])
        self.assertEqual([(r["song_id"], r["canonical_song_id"], r["version"], r["chart_const"])
                          for r in board["n20"]], [(7, 70, "Latest", 15)])
        self.assertEqual((board["n20_avg"], board["total_rating"]), (17.15, 0.34))

    async def test_chunithm_and_ongeki_missing_profiles(self):
        for fetch, text in (("fetch_chunithm", "中二节奏"), ("fetch_ongeki", "音击")):
            for body in (b"", {"userData": None}):
                with self.subTest(fetch=fetch, body=body):
                    session = GameSession(self, lambda *_: (200, body, False))
                    client = self._client(session, "https://mock.invalid")
                    with self.assertRaisesRegex(RinNetError, f"暂无{text}游玩记录"):
                        await getattr(client, fetch)(7)
                    self.assertEqual(len(session.calls), 1)
                    self.assertTrue(session.calls[0][0].endswith("GetUserDataApi"))

    async def test_ongeki_game_marks_and_version_pools(self):
        catalog = {"ongeki": [dict(song(1, "Ordinary Clear", 14), version="bright MEMORY", is_new=True),
                              dict(song(2, "Full Combo", 14), version="Re:Fresh"),
                              dict(song(3, "Perfect", 14), version="re:fresh"),
                              dict(song(4, "Lunatic New", 15, diff=4), version="Re:Fresh"),
                              dict(song(5, "Lunatic Old", 15, diff=4), version="bright")]}

        def entry(i, **extra):
            return dict(dict(musicId=i, level=3, techScoreMax=1000000, clearStatus=1,
                             platinumScoreStar=i), **extra)

        def handle(path, payload):
            self.assertEqual(payload["userId"], 7)
            if path == "/OngekiServlet/GetUserDataApi":
                return 200, {"userData": dict(userName="音击", newPlayerRating=18001, newHighestRating=18002,
                                              playerRating=1400)}, True
            self.assertEqual(path, "/OngekiServlet/GetUserMusicApi")
            self.assertEqual(payload["maxCount"], 50)
            if payload["nextIndex"] == 0:
                return 200, music_page([entry(1, isFullCombo=False), entry(2, isFullCombo=True)], 2), True
            self.assertEqual(payload["nextIndex"], 2)
            details = [entry(3, techScoreMax=1010000, isAllBreake=True, isFullBell=True),
                       entry(4, level=10), entry(5, level=10)]
            return 200, music_page(details, -1), False

        session = GameSession(self, handle)
        client = self._client(session)
        board = await query_ongeki_board(7, client, catalog)
        self.assertEqual(board["profile"]["rating"], 18.001)
        self.assertEqual([r["song_id"] for r in board["b50"]], [5, 1])
        self.assertEqual([r["song_id"] for r in board["n10"]], [3, 4, 2])
        self.assertEqual([r["song_id"] for r in board["p50"]], [3, 2, 1])
        ordinary = board["b50"][1]
        self.assertEqual((ordinary["is_fc"], ordinary["clear_mark_type"], ordinary["marks"], ordinary["tech_rating"]),
                         (False, 0, ["★1"], 15.45))
        perfect, _, fc = board["n10"]
        self.assertEqual((fc["is_fc"], fc["clear_mark_type"], fc["tech_rating"]), (True, 1, 15.55))
        self.assertEqual((perfect["is_ab"], perfect["is_fb"], perfect["is_ab_plus"], perfect["clear_mark_type"],
                          perfect["marks"]), (True, True, True, 3, ["AB+", "FB", "★3"]))
        self.assertEqual((board["b50_part"], board["n10_part"], board["p50_part"], board["total_rating"]),
                         (.638, .974, .023, 1.635))
        self.assertEqual(len(session.calls), 3)

    async def test_ongeki_overlapping_pages_keep_best_per_pool(self):
        catalog = {"ongeki": [dict(song(1, "Old", 14), version="bright"),
                              dict(song(2, "New", 14), version="Re:Fresh")]}

        def handle(path, payload):
            if path.endswith("GetUserDataApi"):
                return 200, {"userData": {"userName": "音击"}}, True
            first = payload["nextIndex"] == 0
            # Each chart's best technical score and best platinum score are on different pages.
            music = [dict(musicId=i, level=3, techScoreMax=1010000 if first == (i == 1) else 1000000,
                          platinumScoreStar=1 if first == (i == 1) else 5,
                          platinumScoreMax=100 if first == (i == 1) else 500) for i in (1, 2)]
            return 200, music_page(music, 2 if first else -1), True

        session = GameSession(self, handle)
        board = await self._client(session).fetch_ongeki(7, catalog)
        self.assertEqual([r["song_id"] for r in board["b50"]], [1])
        self.assertEqual([r["song_id"] for r in board["n10"]], [2])
        self.assertEqual(sorted(r["song_id"] for r in board["p50"]), [1, 2])
        self.assertEqual([board[p][0]["tech_score"] for p in ("b50", "n10")], [1010000, 1010000])
        self.assertEqual([r["platinum_score"] for r in board["p50"]], [500, 500])
        self.assertEqual([r["stars"] for r in board["p50"]], [5, 5])

    async def test_injected_session_never_sends_authorization(self):
        seen, traced = [], []

        async def handle(request):
            seen.append(request.headers.copy())
            if request.path.endswith("GetUserRatingApi"):
                return web.json_response({"userRating": {"rating": 0}})
            return web.json_response({"userData": {"userName": "Offline"}})

        async def trace_start(session, context, params):
            traced.append(params.headers.copy())

        app = web.Application()
        app.router.add_post("/{path:.*}", handle)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        host, port = runner.addresses[0]
        trace = aiohttp.TraceConfig()
        trace.on_request_start.append(trace_start)
        async with aiohttp.ClientSession(headers={"Authorization": "Bearer leak"}, trace_configs=[trace]) as injected:
            client = RinNetClient(f"http://{host}:{port}", session=injected)
            try:
                await client.fetch_maimai(7)
                owned = client._game_session
            finally:
                await client.close()
            self.assertTrue(owned.closed)
            self.assertFalse(injected.closed)
            self.assertEqual(injected.headers["Authorization"], "Bearer leak")
        self.assertFalse(traced)
        self.assertEqual(len(seen), 2)
        self.assertTrue(all("Authorization" not in headers for headers in seen))

    async def test_music_pagination_caps_and_empty_page(self):
        for max_pages, stringify in ((50, True), (100, False)):
            with self.subTest(max_pages=max_pages):
                client = RinNetClient("http://mock.invalid")
                def get_page(_, payload):
                    return music_page([{"musicId": 1}], int(payload["nextIndex"]) + 1)
                with patch.object(client, "_game_post", side_effect=get_page) as post:
                    pages = [page async for page in client._game_music_pages(
                        "/Mock", 7, max_count=50, max_pages=max_pages, stringify=stringify)]
                self.assertEqual(len(pages), max_pages)
                self.assertEqual(post.await_count, max_pages)
        with patch.object(client, "_game_post", return_value={"userMusicList": [], "nextIndex": 1}) as post:
            pages = [page async for page in client._game_music_pages("/Mock", 7, max_count=50, max_pages=100)]
        self.assertEqual(pages, [])
        post.assert_awaited_once()

    async def test_game_rejects_embedded_url_credentials(self):
        client = RinNetClient("http://ignored:secret@mock.invalid", session=Mock())
        with self.assertRaisesRegex(RinNetError, "不要在 URL 中嵌入凭证"):
            await client.fetch_maimai(7)
        client._session.request.assert_not_called()


def tachi_chart(sid, difficulty, game_id, max_plat=None):
    return dict(songID=sid, difficulty=difficulty, isPrimary=True,
                data=dict(inGameID=game_id, maxPlatScore=max_plat, discard="unused"))


class TachiSegaTests(unittest.IsolatedAsyncioTestCase):
    async def test_ongeki_direct_ids_lunatic_and_exact_platinum_max(self):
        seeds = [dict(id="S1", title="キミノヨゾラ哨戒班", artist="Orangestar", unused={"large": True})]
        charts = [tachi_chart("S1", "LUNATIC", 8162, 2401), tachi_chart("S1", "Re:MASTER", 8162, 2401),
                  tachi_chart("S1", "MASTER", 53, 2001), tachi_chart("UNKNOWN", "MASTER", 123, 40)]
        compact = compact_tachi_sega_ids(seeds, charts, "ongeki")
        self.assertEqual(compact, [dict(title="キミノヨゾラ哨戒班", artist="Orangestar", primary_id=53,
                                        alt_ids=[53, 8162], charts={"4": dict(in_game_id=8162, max_plat_score=2401),
                                                                    "3": dict(in_game_id=53, max_plat_score=2001)})])
        # Deliberately collide with an existing ID, and keep an existing notes_total that would give the wrong stars.
        target = dict(song(None, "キミノヨゾラ哨戒班", 14, notes=500), artist="Orangestar")
        target["charts"].append(dict(difficulty=4, jp_constant=15))
        catalog = {"ongeki": [song(53, "Other namespace", 10), target]}
        apply_tachi_sega_ids(catalog["ongeki"], json.loads(json.dumps(compact)), "ongeki")
        self.assertEqual((target["id"], target["alt_ids"]), (53, [53, 8162]))
        self.assertEqual((target["charts"][0]["notes_total"], target["charts"][1]["notes_total"]), (500, 1200))

        for level in (4, 10):
            def handle(path, _):
                if path.endswith("GetUserDataApi"):
                    return 200, {"userData": {"userName": "Test"}}, True
                data = [dict(musicId=53, level=3, techScoreMax=1000000, platinumScoreMax=1960),
                        dict(musicId=8162, level=level, techScoreMax=1000000, platinumScoreMax=2300)]
                return 200, music_page(data, -1), True

            client = GameProtocolTests._client(GameSession(self, handle))
            board = await client.fetch_ongeki(7, catalog)
            self.assertEqual([(r["title"], r["difficulty"], r["chart_const"]) for r in board["b50"]],
                             [(target["title"], 4, 15), (target["title"], 3, 14)])
            platinum, = board["p50"]
            # 1960 / 2001 rounds down to 97% (4 stars), not 98% (5 stars).
            self.assertEqual((platinum["max_plat_score"], platinum["stars"], platinum["plat_rating"]), (2001, 4, .784))

    def test_ongeki_split_lunatic_entries_use_only_their_own_sheet_ids(self):
        title = "Split Track"
        seeds = [dict(id="S1", title=title, artist="Composer"), dict(id="S2", title=title, artist="Other")]
        charts = [tachi_chart("S1", diff, 151, 1001 + i * 200)
                  for i, diff in enumerate(("BASIC", "ADVANCED", "EXPERT", "MASTER"))]
        charts += [tachi_chart("S1", "LUNATIC", 8062, 2401), tachi_chart("S2", "MASTER", 99, 1201)]
        normal = dict(song(None, title, 14), artist="Composer", charts=[dict(difficulty=i) for i in range(4)])
        lunatic = dict(song(151, title, 15, diff=4), artist="Ｃomposer", alt_ids=[151])
        unrelated = dict(song(None, title, 13), artist="Other")
        songs = [normal, lunatic, unrelated]
        entries = compact_tachi_sega_ids(seeds, charts, "ongeki")
        apply_tachi_sega_ids(songs, entries, "ongeki")
        self.assertEqual([(s["id"], s["alt_ids"]) for s in songs], [(151, [151]), (8062, [8062]), (99, [99])])
        self.assertEqual([(c["in_game_id"], c["max_plat_score"], c["notes_total"]) for c in normal["charts"]],
                         [(151, 1001 + i * 200, 500 + i * 100) for i in range(4)])
        self.assertEqual([(c["in_game_id"], c["max_plat_score"], c["notes_total"]) for c in lunatic["charts"]],
                         [(8062, 2401, 1200)])
        board = BoardCatalog(songs, "ongeki", prefer_game_ids=True)
        record = board.enrich({"musicId": 8062, "level": 10})
        self.assertEqual((record["canonical_song_id"], record["difficulty"], record["max_plat_score"]), (8062, 4, 2401))

        # Same artist alone is insufficient: overlapping chart sets are not a normal/Lunatic split.
        ambiguous = [dict(song(None, title, 14), artist="Composer") for _ in range(2)]
        apply_tachi_sega_ids(ambiguous, entries[:1], "ongeki")
        self.assertEqual([s["id"] for s in ambiguous], [None, None])

    def test_title_artist_disambiguation_and_maimai_chunithm_ids(self):
        seeds = [dict(id="S1", title="Shared！", artist="Ａ"), dict(id="S2", title="Shared", artist="B"),
                 dict(id="S3", title="Unique", artist="C"), dict(id="S4", title="Uncertain", artist="D")]
        charts = [tachi_chart("S1", "MASTER", [11, 10011, 11]), tachi_chart("S2", "MASTER", 22),
                  tachi_chart("S3", "MASTER", "33"), tachi_chart("S4", "MASTER", 44)]
        for game in ("maimai", "chunithm"):
            with self.subTest(game=game):
                targets = [dict(title="Shared", id=None, artist="A"), dict(title="Shared", id=99, artist="B"),
                           dict(title="Shared", id=None, artist=""), dict(title="Unique", id="slug"),
                           dict(title="Uncertain", id=None, artist="D"), dict(title="Uncertain", id=None, artist="D")]
                apply_tachi_sega_ids(targets, compact_tachi_sega_ids(seeds, charts, game), game)
                self.assertEqual([s["id"] for s in targets], [11, 99, None, 33, None, None])
                self.assertEqual([s.get("alt_ids") for s in targets], [[11, 10011], [22], None, [33], None, None])

    async def test_deleted_ongeki_song_is_usable_without_arcade_entry(self):
        seeds = [dict(id="S1", title="Archived Track", artist="Composer", data={"displayVersion": "Re:Fresh"}),
                 dict(id="S2", title="Occupied ID", artist="Other")]
        master = tachi_chart("S1", "MASTER", 151, 2001)
        master.update(level="13+", levelNum=13.8)
        master["data"]["levelHistory"] = {"refresh": {"levelNum": "14.2", "level": "14"}}
        expert = dict(tachi_chart("S1", "EXPERT", 151, 1000), level="10", levelNum=10.3)
        collision = tachi_chart("S2", "MASTER", 33, 1000)
        compact = compact_tachi_sega_ids(seeds, [master, expert, collision], "ongeki")
        self.assertEqual(compact[0]["version"], "Re:Fresh")
        self.assertEqual(compact[0]["charts"]["3"]["level_value"], 14.2)
        songs = [song(33, "Existing Track", 12)]
        apply_tachi_sega_ids(songs, compact, "ongeki")
        apply_tachi_sega_ids(songs, compact, "ongeki")
        self.assertEqual([s["title"] for s in songs], ["Existing Track", "Archived Track"])
        archived = songs[1]
        self.assertTrue(archived["tachi_only"])
        self.assertEqual((archived["image_name"], archived["aliases"]), ("", []))
        exp, mas = archived["charts"]
        self.assertEqual((exp["level"], exp["jp_constant"], mas["level"], mas["notes_total"]), ("10", 10.3, "14", 1000))

        def handle(path, _):
            if path.endswith("GetUserDataApi"):
                return 200, {"userData": {"userName": "Test"}}, True
            return 200, music_page([dict(musicId=151, level=3, techScoreMax=935000, platinumScoreMax=1960)], -1), True

        client = GameProtocolTests._client(GameSession(self, handle))
        board = await client.fetch_ongeki(7, {"ongeki": songs})
        result, = board["n10"]
        self.assertEqual((result["title"], result["artist"], result["chart_const"], result["tech_rating"]),
                         ("Archived Track", "Composer", 14.2, 12.2))
        self.assertEqual(board["p50"][0]["stars"], 4)

    async def test_refresh_compacts_and_loads_disk_preserving_failed_game(self):
        fail_ongeki = False
        songs_key, charts_key = SEGA_TACHI_SOURCES["ongeki"]
        requests = []

        async def fetch(url):
            requests.append(url)
            for game, (songs, charts) in SEGA_TACHI_SOURCES.items():
                if url in (URLS[songs], *MIRROR_URLS[songs]):
                    return [dict(id="S1", title="Offline Song", artist="Artist", extra=list(range(50)))]
                if url in (URLS[charts], *MIRROR_URLS[charts]):
                    if game == "ongeki" and (fail_ongeki or url == URLS[charts]):
                        return {"broken": True}
                    return [tachi_chart("S1", "MASTER", 123 if game == "ongeki" or not fail_ongeki else 234)]
            if url == URLS["arcade_geki"]:
                return {"songs": [dict(songId="slug", title="Offline Song", artist="Artist", sheets=[])]}
            raise OSError("offline fixture")

        client = Mock(fetch_json=AsyncMock(side_effect=fetch), fetch_text=AsyncMock(side_effect=OSError),
                      fetch_iidx_bytes=AsyncMock(side_effect=OSError))
        with TemporaryDirectory() as temp:
            cache = ChumaiCache(Path(temp))
            await cache.refresh_all(client, enable_jp_diff=False, enable_chunirec_stats=False)
            self.assertIn(URLS[songs_key], requests)
            self.assertIn(MIRROR_URLS[charts_key][0], requests)
            path = cache.sources_dir / "tachi_sega_ids.json"
            before = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(cache.catalog["ongeki"][0]["id"], 123)
            self.assertEqual(set(before), set(SEGA_TACHI_SOURCES))
            for pair in SEGA_TACHI_SOURCES.values():
                for key in pair:
                    self.assertNotIn(key, cache.raw_sources)
                    self.assertFalse((cache.sources_dir / f"{key}.json").exists())
            requests.clear()
            fail_ongeki = True
            result = await cache.refresh_all(client, enable_jp_diff=False, enable_chunirec_stats=False)
            self.assertIn("tachi_sega_ids:ongeki", result["errors"])
            self.assertIn(MIRROR_URLS[charts_key][-1], requests)
            cold = ChumaiCache(Path(temp))
            cold.load_from_disk(enable_jp_diff=False, enable_chunirec_stats=False)
            saved = cold.raw_sources["tachi_sega_ids"]
            self.assertEqual(saved["ongeki"], before["ongeki"])
            self.assertEqual(saved["maimai"][0]["primary_id"], 234)
            self.assertEqual(cold.find_song("ongeki", 123)["title"], "Offline Song")


class MergeTests(unittest.IsolatedAsyncioTestCase):
    async def test_maimai_max_merge_and_single_sources(self):
        def row(sid, rate, ach, kind="standard"):
            return dict(song_id=sid, song_name="Same", level_index=3, type=kind, dx_rating=rate, achievements=ach)

        lx = Mock(fetch_maimai_profile=AsyncMock(return_value=({"name": "LX"}, {"standard": [row(10, 300, 100.4)]})),
                  fetch_df_maimai_profile=AsyncMock(return_value=({"name": "DF"}, {"dx": [row(20, 310, 100.4)]})))
        rin = Mock(has_credentials=Mock(return_value=True), fetch_maimai=AsyncMock(return_value={
            "profile": {"name": "RIN"}, "b35": [row(30, 310, 100.5), row(10010, 280, 100, "dx")]}))
        catalog = {"maimai": [song(10, "Same", 13.8), song(10010, "Same", 13, kind="dx", is_new=True)]}

        async def query(mode):
            return await query_maimai_board(mode, "qq", "card", lx, rin, catalog, "dev", "df", "user")

        result = await query("all")
        self.assertEqual(result["sources"], ["LX", "DF", "RIN"])
        self.assertEqual(result["source_errors"], {})
        self.assertEqual([(r["source"], r["image_name"]) for r in result["b35"]], [("RIN", "10.png")])
        self.assertEqual([r["chart_type"] for r in result["b15"]], ["dx"])
        self.assertEqual((result["b35_total"], result["b15_total"], result["total_rating"]), (310, 280, 590))
        methods = (lx.fetch_maimai_profile, lx.fetch_df_maimai_profile, rin.fetch_maimai)
        for mode, selected in zip(("lx", "df", "rin"), methods):
            for method in methods:
                method.reset_mock()
            result = await query(mode)
            self.assertEqual(result["sources"], [mode.upper()])
            for method in methods:
                self.assertEqual(method.await_count, int(method is selected))
        rin.fetch_maimai.assert_awaited_once_with("card", catalog=catalog, user_token="user")
        lx.fetch_maimai_profile.side_effect = RuntimeError("secret string")
        rin.has_credentials.return_value = False
        result = await query("all")
        self.assertEqual(result["sources"], ["DF"])
        self.assertEqual(set(result["source_errors"]), {"LX"})
        self.assertNotIn("secret", result["source_errors"]["LX"])
        self.assertEqual(rin.fetch_maimai.await_count, 1)
        lx.fetch_df_maimai_profile.side_effect = RuntimeError("failure")
        with self.assertRaises(BoardQueryError) as err:
            await query("all")
        self.assertEqual(set(err.exception.source_errors), {"LX", "DF"})

    async def test_maimai_trims_both_pools_independently(self):
        def pool(count, kind):
            return [dict(song_id=i, song_name=f"曲{i}", level_index=3, type=kind,
                         achievements=100.5, dx_rating=i) for i in range(1, count + 1)]

        lx = Mock(fetch_maimai_profile=AsyncMock(return_value=({}, {
            "standard": pool(40, "standard"), "dx": pool(20, "dx"),
        })))
        board = await query_maimai_board("lx", "qq", "", lx, None, None)
        self.assertEqual([r["rating"] for r in board["b35"]], list(range(40, 5, -1)))
        self.assertEqual([r["rating"] for r in board["b15"]], list(range(20, 5, -1)))
        self.assertEqual(board["total_rating"], 1000)

    async def test_chunithm_unified_b30(self):
        def r(sid, title, score, diff=3, ds=13):
            return dict(id=sid, song_name=title, level_index=diff, score=score, ds=ds, rating=99)

        lx = Mock(fetch_chunithm_profile=AsyncMock(return_value=({}, {
            "bests": [r(i, f"曲{i}", 1007500) for i in range(35)] + [r(42, "Same", 1009000, 5, 20)],
            "selections": [r(40, "Selected", 1009000)],
        })), fetch_df_chunithm_profile=AsyncMock(return_value=({}, {"new_bests": [r(90, "Same", 1008000)]})))
        rin = Mock(has_credentials=Mock(return_value=True), fetch_chunithm=AsyncMock(return_value={
            "profile": {}, "bests": [r(190, "Same", 1009000, ds=11)]}))
        catalog = {"chunithm": [song(100, "Same", 15.0, is_new=True)]}
        board = await query_chunithm_board("all", "qq", "card", lx, rin, catalog)
        self.assertEqual(len(board["b30"]), 30)
        self.assertNotIn("new_bests", board)
        first, second = board["b30"][:2]
        self.assertEqual((first["title"], first["rating"], first["source"], first["image_name"]),
                         ("Same", 17.15, "RIN", "100.png"))
        self.assertEqual(second["title"], "Selected")
        self.assertEqual(sum(r["title"] == "Same" for r in board["b30"]), 1)
        self.assertEqual(board["b30_avg"], 15.07)
        self.assertIs(board["has_n20"], False)
        self.assertEqual((board["n20"], board["n20_avg"], board["total_rating"], board["region_label"]),
                         ([], 0.0, 15.07, ""))

    async def test_chunithm_all_prefers_catalog_cn_constant_over_df_ds(self):
        catalog = {"chunithm": [song(1, "LX Song", None), song(2, "DF Song", None)]}
        catalog["chunithm"][0]["charts"][0]["level_value"] = 14.0
        catalog["chunithm"][1]["charts"][0]["level_value"] = 13.0
        lx = Mock(fetch_chunithm_profile=AsyncMock(return_value=({}, {
            "bests": [dict(song_id=1, difficulty=3, score=1009000)],
        })), fetch_df_chunithm_profile=AsyncMock(return_value=({}, {
            "new_bests": [dict(song_id=2, difficulty=3, score=1009000, ds=15.0)],
        })))
        board = await query_chunithm_board("all", "qq", "", lx, None, catalog)
        self.assertIs(board["has_n20"], False)
        self.assertEqual([(r["source"], r["chart_const"], r["rating"]) for r in board["b30"]],
                         [("LX", 14.0, 16.15), ("DF", 13.0, 15.15)])

    async def test_chunithm_cn_single_source_pools_and_exact_truncation(self):
        def rec(sid, score=1009000):
            return dict(song_id=sid, difficulty=3, score=score)

        songs = [dict(song(i, f"Song {i}", 15), version="Unrelated JP Release") for i in range(1, 5)]
        for entry in songs:
            entry["charts"][0]["level_value"] = 13.1
        catalog = {"chunithm": songs, "versions": {"chunithm_cn_latest": "CN Test Release"}}
        old = [rec(1, 1010000), rec(2), rec(3, 1009100)]
        new = [rec(1, 1007500), rec(1, 1009000), rec(4, 1007500)]
        lx = Mock(fetch_chunithm_profile=AsyncMock(return_value=({}, dict(bests=old, new_bests=new))),
                  fetch_df_chunithm_profile=AsyncMock(return_value=({}, dict(best=old, new=new))))
        for mode in ("lx", "df"):
            with self.subTest(mode=mode):
                board = await query_chunithm_board(mode, "qq", "", lx, None, catalog)
                self.assertIs(board["has_n20"], True)
                self.assertEqual(board["region_label"], "国服 CN Test Release")
                self.assertEqual([r["song_id"] for r in board["b30"]], [3, 2])
                self.assertEqual([r["song_id"] for r in board["n20"]], [1, 4])
                self.assertEqual(board["n20"][0]["score"], 1009000)  # 旧池的更高分也不能覆盖新池
                self.assertTrue(all(r["chart_const"] == 13.1 for r in board["b30"] + board["n20"]))
                self.assertEqual(board["b30_avg"], 1.01)
                self.assertEqual(board["n20_avg"], 15.17)
                # (15.25 * 3 + 15.10) / 50 = 1.217，截断而非四舍五入。
                self.assertEqual(board["total_rating"], 1.21)
        board = await query_chunithm_board("df", "qq", "", lx, None, {"chunithm": songs})
        self.assertEqual(board["region_label"], "国服")

    async def test_chunithm_cn_excludes_new_pool_before_trimming(self):
        def rec(sid, ds):
            return dict(song_id=sid, difficulty=3, score=1009000, ds=ds)

        old = [rec(i, 12) for i in range(32)] + [rec(100, 15)]
        new = [rec(i, 13 if i != 100 else 11) for i in range(100, 121)]
        lx = Mock(fetch_chunithm_profile=AsyncMock(return_value=({}, dict(bests=old, new_bests=new))))
        board = await query_chunithm_board("lx", "qq", "", lx, None, {})
        self.assertEqual(len(board["b30"]), 30)
        self.assertEqual({r["song_id"] for r in board["n20"]}, set(range(101, 121)))
        self.assertNotIn(100, [r["song_id"] for r in board["b30"]])
        self.assertEqual(board["total_rating"], 14.55)

    async def test_chunithm_jp_dynamic_pools_and_fallback(self):
        def rec(sid, score=1009000, **extra):
            return dict(song_id=sid, difficulty=3, score=score, ds=12, **extra)

        songs = [dict(song(1, "New Song", 15), version=" mate "),
                 dict(song(2, "Old Song", 15), version="Previous")]
        for entry in songs:
            entry["charts"][0]["level_value"] = 13
        rin = Mock(fetch_chunithm=AsyncMock(return_value=dict(
            profile={}, bests=[rec(1, 1010000)], new_bests=[rec(1), rec(2)],
            selections=[rec(3, version="MATE")],
        )))
        for versions, expected_old, expected_new, label in (
            ([{"version": "Previous"}, {"version": " Mate "}], [2], [1, 3], "日服 Mate"),
            ([{"version": "Future"}, {"version": " "}, {}], [1, 2, 3], [], "日服 Future"),
            ([], [3], [1, 2], "日服"),
        ):
            with self.subTest(versions=versions):
                catalog = {"chunithm": songs, "versions": {"chunithm": versions}}
                board = await query_chunithm_board("rin", "qq", "7", None, rin, catalog)
                self.assertIs(board["has_n20"], True)
                self.assertEqual(board["region_label"], label)
                self.assertEqual([r["song_id"] for r in board["b30"]], expected_old)
                self.assertEqual([r["song_id"] for r in board["n20"]], expected_new)
                self.assertEqual(board["total_rating"], 0.96)  # (17.15 + 17.15 + 14.15) / 50
                if expected_new:
                    self.assertEqual(board["n20"][0]["score"], 1010000)
                    self.assertEqual(board["n20"][0]["chart_const"], 15)
                else:
                    self.assertEqual(board["n20_avg"], 0.0)

    def test_chunithm_cache_cn_latest_version(self):
        cache = ChumaiCache(Path("."))  # rebuild_catalog only reads workspace assets; no disk writes
        self.assertEqual(cache.catalog["versions"]["chunithm_cn_latest"], "")
        cache.raw_sources.update(
            df_chu_music=[dict(id=2, version=24000, **{"from": " CHUNITHM New CN "}),
                          dict(id=1, version=23000, **{"from": "CHUNITHM Old CN"})],
            lxns_chu_songs={"songs": [dict(id=1, version=23000), dict(id=2, version=24000)]},
        )
        cache.rebuild_catalog()
        self.assertEqual(cache.catalog["versions"]["chunithm_cn_latest"], "New CN")
        # 水鱼仅旧曲有数值版号，仍必须对照落雪找到新版标签。
        del cache.raw_sources["df_chu_music"][0]["version"]
        cache.rebuild_catalog()
        self.assertEqual(cache.catalog["versions"]["chunithm_cn_latest"], "New CN")
        # 跨源 ID 不同也可用不歧义的曲名回填版本号。
        cache.raw_sources["df_chu_music"][0].update(id=999, title="Latest Song")
        cache.raw_sources["lxns_chu_songs"]["songs"][1]["title"] = "Latest Song"
        cache.rebuild_catalog()
        self.assertEqual(cache.catalog["versions"]["chunithm_cn_latest"], "New CN")
        cache.raw_sources["df_chu_music"].pop(0)
        cache.rebuild_catalog()
        self.assertEqual(cache.catalog["versions"]["chunithm_cn_latest"], "")

    async def test_missing_binding(self):
        with self.assertRaisesRegex(BoardQueryError, "/rinbind <卡号>"):
            await query_ongeki_board("", None, {})
        with self.assertRaisesRegex(BoardQueryError, "/rinbind <卡号>"):
            await query_maimai_board("rin", "qq", "", None, None, {})

    async def test_maimai_b15_preserved_when_catalog_lacks_is_new(self):
        parsed = _arcade_song({"songId": "1001", "title": "NewSong", "sheets": [
            {"type": "dx", "difficulty": "master", "level": "14", "levelValue": 14.2, "internalLevelValue": 14.2}
        ]}, "maimai")
        self.assertIsNone(parsed["is_new"])
        lx = Mock(
            fetch_maimai_profile=AsyncMock(return_value=({"name": "LX"}, {
                "standard": [],
                "dx": [{"song_id": 1001, "song_name": "NewSong", "level_index": 3,
                        "type": "dx", "dx_rating": 310, "achievements": 100.5}],
            })),
            fetch_df_maimai_profile=AsyncMock(side_effect=RuntimeError("skip")),
        )
        board = await query_maimai_board("lx", "qq", "", lx, None, {"maimai": [parsed]})
        self.assertEqual(len(board["b15"]), 1)
        self.assertEqual(len(board["b35"]), 0)
        # 即使曲库显式标为 is_new=False，也不应把来源 B15 误划入 B35。
        parsed_false = dict(parsed, is_new=False)
        board_false = await query_maimai_board("lx", "qq", "", lx, None, {"maimai": [parsed_false]})
        self.assertEqual(len(board_false["b15"]), 1)
        self.assertEqual(len(board_false["b35"]), 0)

    async def test_chunithm_b30_same_title_disambiguation(self):
        lx = Mock(
            fetch_chunithm_profile=AsyncMock(return_value=({}, {
                "bests": [
                    {"id": 101, "song_name": "Prayer", "artist": "Artist A", "level_index": 3, "score": 1009000, "ds": 14.5},
                    {"id": 202, "song_name": "Prayer", "artist": "Artist B", "level_index": 3, "score": 1008500, "ds": 14.2},
                ],
            })),
            fetch_df_chunithm_profile=AsyncMock(side_effect=RuntimeError("skip")),
        )
        catalog = {"chunithm": [
            song(101, "Prayer", 14.5),
            song(202, "Prayer", 14.2),
        ]}
        board = await query_chunithm_board("lx", "qq", "", lx, None, catalog)
        self.assertEqual(len(board["b30"]), 2)
        self.assertEqual({r["song_id"] for r in board["b30"]}, {101, 202})

        # 无数字 song_id 且不在曲库时，按曲名+曲师+难度区分。
        lx_no_id = Mock(
            fetch_chunithm_profile=AsyncMock(return_value=({}, {
                "bests": [
                    {"song_name": "Prayer", "artist": "Artist A", "level_index": 3, "score": 1009000, "ds": 14.5},
                    {"song_name": "Prayer", "artist": "Artist B", "level_index": 3, "score": 1008500, "ds": 14.2},
                ],
            })),
            fetch_df_chunithm_profile=AsyncMock(side_effect=RuntimeError("skip")),
        )
        board_no_id = await query_chunithm_board("lx", "qq", "", lx_no_id, None, {})
        self.assertEqual(len(board_no_id["b30"]), 2)

    async def test_chunithm_b30_same_title_different_id_from_catalog(self):
        # 两条成绩均不命中曲库数字 ID，同曲名同难度但曲师不同，不得折叠到同一 canonical_song_id。
        lx = Mock(
            fetch_chunithm_profile=AsyncMock(return_value=({}, {
                "bests": [
                    {"id": 9001, "song_name": "Prayer", "artist": "Artist A", "level_index": 3, "score": 1009000, "ds": 14.5},
                    {"id": 9002, "song_name": "Prayer", "artist": "Artist B", "level_index": 3, "score": 1008500, "ds": 14.2},
                ],
            })),
            fetch_df_chunithm_profile=AsyncMock(side_effect=RuntimeError("skip")),
        )
        catalog_both = {"chunithm": [
            dict(song(101, "Prayer", 14.5), artist="Artist A"),
            dict(song(202, "Prayer", 14.2), artist="Artist B"),
        ]}
        board_both = await query_chunithm_board("lx", "qq", "", lx, None, catalog_both)
        self.assertEqual(len(board_both["b30"]), 2)
        self.assertEqual({r["canonical_song_id"] for r in board_both["b30"]}, {101, 202})

        catalog_one = {"chunithm": [dict(song(101, "Prayer", 14.5), artist="Artist A")]}
        board_one = await query_chunithm_board("lx", "qq", "", lx, None, catalog_one)
        self.assertEqual(len(board_one["b30"]), 2)
        self.assertEqual({r["canonical_song_id"] for r in board_one["b30"]}, {101, 9002})

    async def test_chunithm_b30_artist_prefix_not_collapsed_and_df_preserves_artist(self):
        from core.lxns_client import _normalize_df_chunithm

        _, df_bests = _normalize_df_chunithm({
            "nickname": "DF",
            "records": {
                "b30": [
                    {"mid": 9002, "title": "Prayer", "artist": "Artist A Remix", "level_index": 3, "score": 1008500, "ds": 14.2},
                ],
                "n20": [],
            },
        })
        self.assertEqual(df_bests["bests"][0]["artist"], "Artist A Remix")

        lx = Mock(
            fetch_chunithm_profile=AsyncMock(return_value=({}, {
                "bests": [
                    {"id": 9001, "song_name": "Prayer", "artist": "Artist A", "level_index": 3, "score": 1009000, "ds": 14.5},
                ],
            })),
            fetch_df_chunithm_profile=AsyncMock(return_value=({}, df_bests)),
        )
        catalog = {"chunithm": [dict(song(101, "Prayer", 14.5), artist="Artist A")]}
        board = await query_chunithm_board("all", "qq", "", lx, None, catalog)
        self.assertEqual(len(board["b30"]), 2)
        self.assertEqual({r["canonical_song_id"] for r in board["b30"]}, {101, 9002})
        self.assertEqual({r["artist"] for r in board["b30"]}, {"Artist A", "Artist A Remix"})

    async def test_rinnet_https_enforcement(self):
        session = Mock()
        session.request = Mock()
        remote = RinNetClient("http://example.com", protocol="portal", username="u", password="p", access_token="tok", session=session)
        with self.assertRaises(RinNetError):
            await remote.fetch_maimai("123456")
        session.request.assert_not_called()

        for allowed_url in ("http://127.0.0.1:8080", "http://localhost:8080", "http://[::1]:8080"):
            with self.subTest(url=allowed_url):
                ok_session = MockSession(lambda m, u, kw: (200, {"data": {} if "profile" in u else []}))
                client = RinNetClient(allowed_url, protocol="portal", access_token="tok", session=ok_session)
                res = await client.fetch_maimai("123456")
                self.assertIn("b35", res)

    async def test_maimai_lxns_float_dx_rating_floored_and_cn_const_preserved(self):
        # 曲库缺失国服 level_value 但有 jp_constant=14.0 时，国服 LX 应保留成绩自带的 ds=13.8
        catalog = {"maimai": [
            dict(id=501, title="CNChart", artist="A", charts=[dict(difficulty=3, jp_constant=14.0, type="dx")]),
        ]}
        lx = Mock(
            fetch_maimai_profile=AsyncMock(return_value=({"name": "LX"}, {
                "standard": [
                    {"song_id": 501, "song_name": "CNChart", "level_index": 3, "type": "dx",
                     "achievements": 100.5, "dx_rating": 310.6656, "ds": 13.8},
                    {"song_id": 502, "song_name": "NoConst", "level_index": 3, "type": "standard",
                     "achievements": 100.5, "dx_rating": 310.6656},
                ],
                "dx": [],
            })),
            fetch_df_maimai_profile=AsyncMock(side_effect=RuntimeError("skip")),
        )
        board = await query_maimai_board("lx", "qq", "", lx, None, catalog)
        self.assertEqual(board["b35"][0]["chart_const"], 13.8)
        self.assertEqual(board["b35"][0]["rating"], 310)
        self.assertIsInstance(board["b35"][0]["rating"], int)
        self.assertEqual(board["b35"][1]["rating"], 310)
        self.assertIsInstance(board["b35"][1]["rating"], int)
        self.assertEqual(board["b35_total"], 620)
        self.assertEqual(board["total_rating"], 620)
