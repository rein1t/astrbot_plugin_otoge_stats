# -*- coding: utf-8 -*-
"""main.py 入口防呆（chumai_query_profile）离线单元测试。"""

from __future__ import annotations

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
    pkg_name = "astrbot_plugin_chumai_stats"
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

            @staticmethod
            def llm_tool(name: str = ""):
                def _dec(fn):
                    return fn

                return _dec

            @staticmethod
            def command(*args, **kwargs):
                def _dec(fn):
                    return fn

                return _dec

            @staticmethod
            def permission_type(*args, **kwargs):
                def _dec(fn):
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
            _data_dir = Path(tempfile.gettempdir()) / "chumai_stats_test_data"

            @classmethod
            def get_data_dir(cls, plugin_name: str) -> Path:
                cls._data_dir.mkdir(parents=True, exist_ok=True)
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

    async def send(self, result: object) -> None:
        self.sent.append(result)


class TestMainProfileGuard(unittest.IsolatedAsyncioTestCase):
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
                    out_card = Path(tmp) / f"card_{game}.png"
                    out_card.write_bytes(b"png")

                    with (
                        patch.object(
                            plugin_main,
                            "fetch_best_profile",
                            new=AsyncMock(return_value=(fake_player, fake_bests, "数据源：水鱼")),
                        ) as mock_fetch,
                        patch.object(
                            plugin_main,
                            "generate_sunny_roast",
                            new=AsyncMock(return_value={"title": "标题", "roast": "正文", "summary": "总结"}),
                        ),
                        patch.object(plugin_main, "render_review_card", return_value=out_card),
                    ):
                        reply = await plugin.chumai_query_profile(
                            event=event,
                            game=game,
                            friend_code=" 123456789 ",
                        )

                    self.assertIn("锐评分析长图已直接发出", reply)
                    mock_fetch.assert_awaited_once()
                    kwargs = mock_fetch.await_args.kwargs
                    self.assertEqual(kwargs["qq"], "123456789")
                    self.assertEqual(kwargs["friend_code"], "")
                    self.assertEqual(len(event.sent), 1)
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
                out_card = Path(tmp) / "card_fc.png"
                out_card.write_bytes(b"png")
                with (
                    patch.object(
                        plugin_main,
                        "fetch_best_profile",
                        new=AsyncMock(return_value=({"name": "Friend", "rating": 15200}, {"standard": [], "dx": []}, "数据源：落雪")),
                    ) as mock_fetch,
                    patch.object(
                        plugin_main,
                        "generate_sunny_roast",
                        new=AsyncMock(return_value={"title": "标题", "roast": "正文", "summary": "总结"}),
                    ),
                    patch.object(plugin_main, "render_review_card", return_value=out_card),
                ):
                    await plugin.chumai_query_profile(
                        event=event,
                        game="maimai",
                        friend_code="123456789012345",
                    )

                kwargs = mock_fetch.await_args.kwargs
                self.assertEqual(kwargs["qq"], "")
                self.assertEqual(kwargs["friend_code"], "123456789012345")
            finally:
                await plugin.terminate()
