# -*- coding: utf-8 -*-
"""main.py 入口防呆（chumai_query_profile）离线单元测试。"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


def _load_plugin_main():
    """在无 AstrBot 运行时环境中以轻量化 stub 加载 main.py。"""
    pkg_root = Path(__file__).resolve().parent.parent
    pkg_name = "astrbot_plugin_otoge_stats"
    mod_name = f"{pkg_name}.main"
    if mod_name in sys.modules:
        return sys.modules[mod_name]

    # 仅在缺失时注入最小 astrbot stub
    if "astrbot" not in sys.modules:
        astrbot_mod = types.ModuleType("astrbot")
        api_mod = types.ModuleType("astrbot.api")
        event_mod = types.ModuleType("astrbot.api.event")
        star_mod = types.ModuleType("astrbot.api.star")
        core_mod = types.ModuleType("astrbot.core")
        cfg_pkg = types.ModuleType("astrbot.core.config")
        cfg_mod = types.ModuleType("astrbot.core.config.astrbot_config")

        class _Logger:
            def info(self, *args, **kwargs):
                pass

            def warning(self, *args, **kwargs):
                pass

            def debug(self, *args, **kwargs):
                pass

        class _Filter:
            class PermissionType:
                ADMIN = "admin"

            class EventMessageType:
                ALL = "all"

            @staticmethod
            def event_message_type(*args, **kwargs):
                def _dec(fn):
                    return fn
                return _dec

            @staticmethod
            def llm_tool(name: str = ""):
                def _dec(fn):
                    return fn

                return _dec

            @staticmethod
            def command(name, *, alias=()):
                def _dec(fn):
                    fn.command_names = (name, *alias)
                    return fn

                return _dec

            @staticmethod
            def permission_type(permission):
                def _dec(fn):
                    fn.required_permission = permission
                    return fn

                return _dec

        class _AstrMessageEvent:
            pass

        class _Context:
            pass

        class _Star:
            def __init__(self, context=None) -> None:
                self.context = context

        class _StarTools:
            _data_dir = Path.cwd()

            @classmethod
            def get_data_dir(cls, plugin_name: str) -> Path:
                return cls._data_dir

        def _register(*args, **kwargs):
            def _dec(cls):
                return cls

            return _dec

        class _AstrBotConfig(dict):
            pass

        api_mod.logger = _Logger()
        event_mod.AstrMessageEvent = _AstrMessageEvent
        event_mod.filter = _Filter()
        star_mod.Context = _Context
        star_mod.Star = _Star
        star_mod.StarTools = _StarTools
        star_mod.register = _register
        cfg_mod.AstrBotConfig = _AstrBotConfig

        sys.modules["astrbot"] = astrbot_mod
        sys.modules["astrbot.api"] = api_mod
        sys.modules["astrbot.api.event"] = event_mod
        sys.modules["astrbot.api.star"] = star_mod
        sys.modules["astrbot.core"] = core_mod
        sys.modules["astrbot.core.config"] = cfg_pkg
        sys.modules["astrbot.core.config.astrbot_config"] = cfg_mod

    if pkg_name not in sys.modules:
        pkg_mod = types.ModuleType(pkg_name)
        pkg_mod.__path__ = [str(pkg_root)]
        sys.modules[pkg_name] = pkg_mod

    spec = importlib.util.spec_from_file_location(mod_name, pkg_root / "main.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


class _StubEvent:
    def __init__(self, sender_id: str, message_str: str) -> None:
        self._sender_id = sender_id
        self.message_str = message_str
        self.sent: list[object] = []

    def get_sender_id(self) -> str:
        return self._sender_id

    @staticmethod
    def image_result(path: str) -> tuple[str, str]:
        return ("image", path)

    plain_result = staticmethod(str)

    async def send(self, result: object) -> None:
        self.sent.append(result)


class TestProfileQueryGuard(unittest.TestCase):
    """防误触守卫：未提音游词且无好友码时必须拦截，明确提音游词才放行。"""

    def test_should_allow_profile_query_guard(self) -> None:
        plugin_main = _load_plugin_main()
        guard = plugin_main.should_allow_profile_query

        # 日常聊群友/锐评自己，未提音游词 -> 必须拦截
        self.assertIsNone(plugin_main._RHYTHM_GAME_GUARD_RE.search("锐评一下群友小王"))
        self.assertFalse(guard("锐评一下群友小王"))
        self.assertFalse(guard("奶汐锐评一下我"))
        self.assertFalse(guard("帮我看看这个人的发言怎么样"))

        # 明确提到音游词 -> 放行
        self.assertIsNotNone(plugin_main._RHYTHM_GAME_GUARD_RE.search("帮我看看舞萌 B50"))
        self.assertTrue(guard("帮我看看舞萌 B50"))
        self.assertTrue(guard("看看我的 chunithm rating"))
        self.assertTrue(guard("查分 B30 N20 S10"))

        # 显式提供好友码时直接放行，即使消息里没有音游词
        self.assertTrue(guard("帮我看看这个人", "123456789012345"))

    def test_guard_regex_matches_main_module_regex(self) -> None:
        plugin_main = _load_plugin_main()
        self.assertEqual(plugin_main._RHYTHM_GAME_GUARD_RE.flags & 2, 2)  # re.IGNORECASE


class TestMainProfileQuery(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        plugin_main = _load_plugin_main()
        patcher = patch.object(plugin_main.ChumaiStatsPlugin, "_ensure_bg_task")
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_chumai_query_profile_clears_friend_code_when_equal_to_sender_id(self) -> None:
        plugin_main = _load_plugin_main()
        with tempfile.TemporaryDirectory() as tmp:
            plugin_main.StarTools._data_dir = Path(tmp)
            plugin = plugin_main.ChumaiStatsPlugin(
                context=object(),
                config={"developer_token": "lx-tok", "diving_fish_token": "df-tok"},
            )
            try:
                for game in ("maimai", "chunithm"):
                    event = _StubEvent(sender_id="123456789", message_str=f"查一下我的 {game} b50")
                    fake_player = {"name": "Tester", "rating": 15000 if game == "maimai" else 16.5}
                    fake_bests = (
                        {"standard": [], "dx": []}
                        if game == "maimai"
                        else {"bests": [], "new_bests": [], "selections": []}
                    )

                    with patch.object(
                        plugin_main,
                        "fetch_best_profile",
                        new=AsyncMock(return_value=(fake_player, fake_bests, "数据源：水鱼")),
                    ) as mock_fetch:
                        reply = await plugin.chumai_query_profile(
                            event=event,
                            game=game,
                            friend_code=" 123456789 ",
                        )

                    mock_fetch.assert_awaited_once()
                    kwargs = mock_fetch.await_args.kwargs
                    self.assertEqual(kwargs["qq"], "123456789")
                    self.assertEqual(kwargs["friend_code"], "")
                    # 直接返回结构化文字总结，不再出图
                    self.assertIsInstance(reply, str)
                    self.assertIn("Tester", reply)
                    self.assertIn("【", reply)
                    self.assertNotIn("chumai_render_review_card", reply)
                    self.assertNotIn("锐评", reply)
                    self.assertEqual(event.sent, [])
            finally:
                await plugin.terminate()

    async def test_chumai_query_profile_keeps_real_friend_code(self) -> None:
        plugin_main = _load_plugin_main()
        with tempfile.TemporaryDirectory() as tmp:
            plugin_main.StarTools._data_dir = Path(tmp)
            plugin = plugin_main.ChumaiStatsPlugin(
                context=object(),
                config={"developer_token": "lx-tok"},
            )
            try:
                event = _StubEvent(sender_id="123456789", message_str="帮我查好友码 123456789012345 的 b50")
                with patch.object(
                    plugin_main,
                    "fetch_best_profile",
                    new=AsyncMock(
                        return_value=(
                            {"name": "Friend", "rating": 15200},
                            {"standard": [], "dx": []},
                            "数据源：落雪",
                        )
                    ),
                ) as mock_fetch:
                    reply = await plugin.chumai_query_profile(
                        event=event,
                        game="maimai",
                        friend_code="123456789012345",
                    )

                kwargs = mock_fetch.await_args.kwargs
                self.assertEqual(kwargs["qq"], "")
                self.assertEqual(kwargs["friend_code"], "123456789012345")
                self.assertIn("Friend", reply)
                self.assertEqual(event.sent, [])
            finally:
                await plugin.terminate()

    async def test_chumai_query_profile_blocked_without_rhythm_keyword(self) -> None:
        plugin_main = _load_plugin_main()
        with tempfile.TemporaryDirectory() as tmp:
            plugin_main.StarTools._data_dir = Path(tmp)
            plugin = plugin_main.ChumaiStatsPlugin(context=object(), config={})
            try:
                event = _StubEvent(sender_id="987654321", message_str="锐评一下群友小王")
                with patch.object(
                    plugin_main, "fetch_best_profile", new=AsyncMock()
                ) as mock_fetch:
                    reply = await plugin.chumai_query_profile(event=event, game="maimai")

                mock_fetch.assert_not_awaited()
                self.assertIn("严禁查 B50", reply)
                self.assertEqual(event.sent, [])
            finally:
                await plugin.terminate()

    async def test_plugin_no_longer_exposes_review_card_tool(self) -> None:
        plugin_main = _load_plugin_main()
        with tempfile.TemporaryDirectory() as tmp:
            plugin_main.StarTools._data_dir = Path(tmp)
            plugin = plugin_main.ChumaiStatsPlugin(context=object(), config={})
            try:
                self.assertFalse(hasattr(plugin, "chumai_render_review_card"))
                self.assertFalse(hasattr(plugin_main, "render_review_card"))
                self.assertFalse(hasattr(plugin_main, "generate_sunny_roast"))
                # 保留的工具仍然存在
                self.assertTrue(hasattr(plugin, "chumai_query_profile"))
                self.assertTrue(hasattr(plugin, "chumai_query_song"))
                self.assertTrue(hasattr(plugin, "chumai_chuni_rate_rank"))
                self.assertTrue(hasattr(plugin, "cmd_refresh"))
                self.assertTrue(callable(getattr(plugin, "cmd_refresh", None)))
            finally:
                await plugin.terminate()


class TestMainArcade(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.main = _load_plugin_main()
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        get_dir = patch.object(self.main.StarTools, "get_data_dir", return_value=Path(root.name))
        no_start = patch.object(self.main.ChumaiStatsPlugin, "_ensure_bg_task")
        self.get_data_dir = get_dir.start()
        no_start.start()
        self.addCleanup(get_dir.stop)
        self.addCleanup(no_start.stop)
        self.plugin = self.main.ChumaiStatsPlugin(object(), {})
        self.addAsyncCleanup(self.plugin.terminate)
        self.plugin.client._get_session = AsyncMock(return_value=object())
        self.summary = {"maimai_songs": 1, "chunithm_songs": 2, "ongeki_songs": 3,
                        "chunirec_records": 0, "errors": {}}

    def test_plugin_identity(self):
        self.get_data_dir.assert_called_once_with("astrbot_plugin_otoge_stats")
        plugin_dir = Path(__file__).resolve().parents[1]
        self.assertEqual(plugin_dir.name, "astrbot_plugin_otoge_stats")
        metadata = (plugin_dir / "metadata.yaml").read_text(encoding="utf-8").splitlines()
        for line in ('name: "astrbot_plugin_otoge_stats"', 'display_name: "音游统计信息"',
                     'desc: "音游统计信息"', 'short_desc: "音游统计信息"', 'version: "1.0.0"'):
            self.assertIn(line, metadata)
        self.assertEqual(self.main.PLUGIN_VERSION, "1.0.0")

    async def test_manual_refresh_sync_is_nonblocking_and_optional(self):
        handler = self.plugin.cmd_refresh
        self.assertEqual(handler.command_names, ("refresh", "chumai_refresh"))
        self.assertEqual(handler.required_permission, self.main.filter.PermissionType.ADMIN)
        routes = {name: handler for name in handler.command_names}
        self.plugin._do_refresh = AsyncMock(return_value=self.summary)

        async def invoke(name):
            event = _StubEvent("1", f"/{name}")
            replies = [reply async for reply in routes[name](event)]
            self.assertEqual(len(replies), 2)
            self.assertIn("正在刷新", replies[0])
            self.assertIn("刷新完成", replies[1])
        entered = asyncio.Event()
        release = asyncio.Event()

        async def slow_sync(*args):
            entered.set()
            await release.wait()

        with patch.object(self.main, "sync_all_jackets", new=AsyncMock(side_effect=slow_sync)) as sync:
            self.plugin.config["jacket_auto_sync"] = False
            await invoke("refresh")
            self.assertIsNone(self.plugin._jacket_task)
            self.plugin.config["jacket_auto_sync"] = True
            await invoke("chumai_refresh")
            self.assertEqual(self.plugin._do_refresh.await_count, 2)
            await asyncio.wait_for(entered.wait(), 1)
            self.assertFalse(self.plugin._jacket_task.done())
            release.set()
            await self.plugin._jacket_task
            sync.assert_awaited_once_with(
                self.plugin.client._get_session.return_value, self.plugin.cache.data_dir, self.plugin.cache.catalog,
            )

    async def test_background_refresh_logs_bare_timeout_type(self):
        self.plugin.cache.needs_refresh = lambda hours: True
        self.plugin._do_refresh = AsyncMock(side_effect=asyncio.TimeoutError())
        with patch.object(self.main.logger, "warning") as warning:
            await self.plugin._background_refresh_loop()
        warning.assert_called_once_with("otoge_stats 后台刷新循环异常退出：%s", "TimeoutError: ")

    async def test_background_start_and_scheduled_refresh_sync(self):
        self.plugin._do_refresh = AsyncMock(return_value=self.summary)
        self.plugin.cache.needs_refresh = lambda hours: False
        started = asyncio.Event()
        scheduled = asyncio.Event()
        count = 0

        async def observe_sync(*args):
            nonlocal count
            count += 1
            if count == 1:
                started.set()
            elif count == 2:
                scheduled.set()

        tick = asyncio.Event()
        real_sleep = asyncio.sleep

        async def controlled_sleep(seconds):
            if seconds < 3600:
                await real_sleep(seconds)
            else:
                await tick.wait()
                tick.clear()

        with patch.object(self.main, "sync_all_jackets", new=AsyncMock(side_effect=observe_sync)), \
                patch.object(self.main.asyncio, "sleep", side_effect=controlled_sleep):
            self.plugin._bg_task = asyncio.create_task(self.plugin._background_refresh_loop())
            await asyncio.wait_for(started.wait(), 1)
            self.plugin._do_refresh.assert_not_awaited()
            tick.set()
            await asyncio.wait_for(scheduled.wait(), 1)
            self.plugin._do_refresh.assert_awaited_once()

    async def test_rank_prefers_local_arcade_cover_and_passes_catalog_for_missing(self):
        cover = self.plugin.cache.data_dir / "jackets" / "chunithm" / "cover.jpg"
        cover.parent.mkdir(parents=True)
        cover.write_bytes(b"local")
        items = [{"song_id": None, "image_name": "cover.jpg"}, {"song_id": 2, "image_name": "other.jpg"}]
        card = self.plugin.cache.data_dir / "rank.png"
        with patch.object(self.main, "query_chuni_rate_rank", return_value={"items": items}), \
                patch.object(self.main, "render_chuni_rank_card", side_effect=ValueError("render intercepted")) as render, \
                patch.object(self.main, "ensure_jackets", new=AsyncMock(return_value={"other.jpg": card})) as ensure:
            event = _StubEvent("1", "14+ 鸟率")
            reply = await self.plugin.chumai_chuni_rate_rank(event, "14+")
        self.assertEqual(reply, "render intercepted")
        self.assertIs(ensure.await_args.kwargs["catalog"], self.plugin.cache.catalog)
        self.assertEqual(ensure.await_args.kwargs["image_names"], ["other.jpg"])
        self.assertEqual(render.call_args.args[2], {"cover.jpg": cover, "other.jpg": card})

    async def test_chuni_rate_rank_cancel_during_render_cleans_up(self):
        import threading
        started = threading.Event()
        release = threading.Event()
        cards_dir = self.plugin.cache.data_dir / "tmp_cards"

        def slow_render(rank_data, out_dir, jacket_map, *_args):
            out_dir.mkdir(parents=True, exist_ok=True)
            out = out_dir / "slow_rank.png"
            started.set()
            release.wait(timeout=2.0)
            out.write_bytes(b"fake-png")
            return out

        with patch.object(self.main, "query_chuni_rate_rank", return_value={"items": []}), \
                patch.object(self.main, "render_chuni_rank_card", side_effect=slow_render):
            event = _StubEvent("1", "14+ 鸟率")
            task = asyncio.create_task(self.plugin.chumai_chuni_rate_rank(event, "14+"))
            await asyncio.to_thread(started.wait, 2.0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            release.set()
            await asyncio.sleep(0.05)
        self.assertEqual(list(cards_dir.glob("*.png")), [])

    async def test_chuni_rank_slash_commands_and_removed_progress(self):
        for old_attr in ("cmd_chuni_progress", "cmd_chuni_progress_cn", "cmd_chu_progress"):
            self.assertFalse(hasattr(self.plugin, old_attr))

        # 缺失定数参数 -> 返回友好中文提示
        ev_empty = _StubEvent("1", "/鸟率")
        replies = [r async for r in self.plugin.cmd_chuni_sss_rank(ev_empty)]
        self.assertEqual(len(replies), 1)
        self.assertIn("用法：/鸟率", replies[0])

        # 多参数完整解析 + 本地曲绘 + 发送 PNG + 清理临时文件
        from PIL import Image
        cover = self.plugin.cache.data_dir / "jackets" / "chunithm" / "rank_cov.jpg"
        cover.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64), (120, 80, 220)).save(cover)

        sample_rank = {
            "constant_label": "14.7–14.9",
            "metric": "sss_plus",
            "metric_label": "鸟加率",
            "order": "asc",
            "order_label": "从低到高 · 诈称向",
            "difficulty": "ULT",
            "total_count": 1,
            "shown_count": 1,
            "top_rate": 12.3,
            "median_rate": 12.3,
            "items": [{
                "rank": 1, "song_id": 100, "image_name": "rank_cov.jpg",
                "title": "Test Track", "artist": "Artist", "diff": "ULT",
                "ds": 14.9, "players": 2000, "sss_plus_rate": 12.3, "sss_rate": 40.0,
                "fc_rate": 5.0, "aj_rate": 1.0, "verdict": "诈称",
            }],
        }
        cards_dir = self.plugin.cache.data_dir / "tmp_cards"
        with patch.object(self.main, "query_chuni_rate_rank", return_value=sample_rank) as q_mock:
            ev1 = _StubEvent("1", "/鸟加率 14.7-14.9 最低 ult 15")
            res1 = [r async for r in self.plugin.cmd_chuni_sss_plus_rank(ev1, "14.7-14.9")]
            self.assertEqual(res1, [])
            q_mock.assert_called_once_with(
                catalog=self.plugin.cache.catalog,
                constant_spec="14.7-14.9",
                metric="sss_plus",
                order="asc",
                limit=15,
                difficulty="ult",
            )
            self.assertEqual(len(ev1.sent), 1)
            self.assertEqual(ev1.sent[0][0], "image")
            self.assertEqual(list(cards_dir.glob("*.png")), [])

            q_mock.reset_mock()
            ev2 = _StubEvent("1", "/churank 14+ sss+ 低 8")
            res2 = [r async for r in self.plugin.cmd_chuni_rank(ev2, "14+")]
            self.assertEqual(res2, [])
            q_mock.assert_called_once_with(
                catalog=self.plugin.cache.catalog,
                constant_spec="14+",
                metric="sss_plus",
                order="asc",
                limit=8,
                difficulty="",
            )
            self.assertEqual(len(ev2.sent), 1)

    async def test_chuni_rate_rank_handles_none_secondary_metric(self):
        sample_rank = {
            "constant_label": "14.5",
            "metric": "sss_plus",
            "metric_label": "鸟加率",
            "order": "desc",
            "order_label": "从高到低 · 逆诈称向",
            "difficulty": "",
            "total_count": 1,
            "shown_count": 1,
            "top_rate": 25.0,
            "median_rate": 25.0,
            "items": [{
                "rank": 1, "song_id": 101, "image_name": "",
                "title": "No Secondary", "artist": "", "diff": "MAS",
                "ds": 14.5, "players": 500, "sss_plus_rate": 25.0, "sss_rate": None,
                "fc_rate": None, "aj_rate": None, "verdict": "逆诈称",
            }],
        }
        fake_card = self.plugin.cache.data_dir / "tmp_cards" / "fake.png"
        fake_card.parent.mkdir(parents=True, exist_ok=True)
        fake_card.write_bytes(b"png")
        with patch.object(self.main, "query_chuni_rate_rank", return_value=sample_rank), \
                patch.object(self.main, "render_chuni_rank_card", return_value=fake_card):
            ev = _StubEvent("1", "14.5 鸟加率")
            reply = await self.plugin.chumai_chuni_rate_rank(ev, "14.5")
        self.assertIn("鸟加率 25.00% / 鸟率 —", reply)


if __name__ == "__main__":
    unittest.main()
