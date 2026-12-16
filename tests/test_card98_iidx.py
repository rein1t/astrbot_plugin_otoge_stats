from __future__ import annotations

import asyncio
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
from PIL import Image

from core import song_info_render as render
from core.board_records import BoardCatalog
from core.board_render import _HELP
from core.cache import ChumaiCache
from core.iidx_catalog import (
    IIDX_DIFFICULTIES, IIDX_SOURCES, build_iidx_catalog, compact_iidx_charts,
    iidx_generation, parse_textage_bpm, validate_iidx_songs,
)
from core.jackets import arcade_jacket_url, ensure_jackets, resolve_jacket_path, sync_all_jackets
from core.lxns_client import DEFAULT_HEADERS, FALLBACK_URLS, URLS, ChumaiHttpClient
from core.parsers import propagate_cross_game_aliases
from core.song_info import parse_what_song_query, resolve_song_info_cards
from extra_fixtures import iidx_payloads
from test_song_info import _StubEvent, _load_plugin_main


def song(title, sid, artist="Amuro vs Killer", **extra):
    return {"id": sid, "title": title, "artist": artist, "data": {"displayVersion": "12", "genre": "HUMAN SEQUENCER"}, **extra}


def sheet(sid, difficulty="ANOTHER", *, primary=True, level="12", **data):
    return {"songID": sid, "difficulty": difficulty, "isPrimary": primary, "level": level, "levelNum": 12,
            "data": {"notecount": 2000, "hashSHA256": "discard me", **data}, "versions": ["33"]}


def textage(titles, bpms):
    t = "titletbl={\n" + ",\n".join(f"'{k}':[{v}]" for k, v in titles.items()) + "\n};"
    d = "datatbl={\n" + ",\n".join(f"'{k}':[{('0,' * 11)}{v}]" for k, v in bpms.items()) + "\n};"
    return t.encode("cp932"), d.encode("cp932")


class TestIidxSources(unittest.TestCase):
    def test_compact_only_primary_official_sheets(self):
        data = [sheet('S100', primary=False, notecount=1), sheet('S100', 'All Scratch ANOTHER'),
                sheet('S100', 'BEGINNER', level='1', inGameID=[12004, 81004, 12004]),
                sheet('S100', level=None, ncTier={'text': '12A', 'value': 12.2}, hcTier={'text': '12S+'})]
        sp = compact_iidx_charts(data)
        dp = compact_iidx_charts([sheet('S100', dpTier={'text': '12.5'})])
        self.assertEqual(sp, {'S100': [dict(difficulty='BEGINNER', level=1, notecount=2000, inGameID=[12004, 81004]),
                                      dict(difficulty='ANOTHER', level=12, notecount=2000, ncTier='12A', hcTier='12S+')]})
        info, = build_iidx_catalog([song('冥', 'S100')], sp, dp, {})
        self.assertEqual([(c['type'], c['difficulty_name'], c['level']) for c in info['charts']],
                         [('sp', 'BEGINNER', '1'), ('sp', 'ANOTHER', '12'), ('dp', 'ANOTHER', '12')])
        self.assertEqual(info['charts'][-1]['dpTier'], '12.5')
        with self.assertRaises(ValueError):
            compact_iidx_charts([sheet('S100', primary=1)])
        with self.assertRaises(ValueError):
            compact_iidx_charts([sheet('S100', primary=False)])
        with self.assertRaises(ValueError):
            validate_iidx_songs([song('Alpha', 'S1'), song('Beta', 'S1')])

    def test_textage_cp932_html_id_then_title_and_bad_numbers(self):
        titles = {'id': 'SS,12004,0,"GENRE"/*comment*/,"DJ","別の曲".fontcolor("#fff")',
                  'b': '1,201,0,"","","紅蓮","<br> - mix"',
                  'x': r'''1,202,0,"","DJ \"X\"","New, Song"'''}
        titles.update({'dash': '1,301,0,"","","dash"', 'unknown': '1,302,0,"","","unknown"'})
        bpms = {'id': '"<font color=\'red\'>66</font>～200"', 'b': '"147"', 'x': '"128.5"',
                'dash': '"-"', 'unknown': '"?"'}
        parsed = parse_textage_bpm(*textage(titles, bpms))
        self.assertEqual(parsed['by_id'], {'12004': [66, 200], '201': [147, 147], '202': [128.5, 128.5]})
        songs = [song('別の曲', 'S100'), song('紅蓮 - mix', 'S101'), song('紅蓮 - mix', 'S102')]
        sp = compact_iidx_charts([sheet('S100', inGameID=[81004, 12004]), sheet('S102', inGameID=77)])
        a, b, c = build_iidx_catalog(songs, sp, {}, parsed)
        self.assertEqual(a['bpm'], {'min': 66, 'max': 200})
        self.assertEqual(b['bpm'], {'min': 147, 'max': 147})
        self.assertIsNone(c['bpm'])  # Do not override a present, unmatched inGameID by title.
        good_titles, good_data = textage(titles, bpms)
        for bad in (b'<html>down</html>', good_data[:-3], b'\x81'):
            with self.assertRaises(ValueError):
                parse_textage_bpm(good_titles, bad)

    def test_primary_chart_type_validation_rejects_whole_response(self):
        valid = sheet('S100', notecount=0, inGameID=[5, 6], hcTier={'text': '11差'})
        self.assertEqual(compact_iidx_charts([valid])['S100'][0]['notecount'], 0)
        invalid = {'notecount': [-1, True, 1.0, '20'], 'inGameID': [0, -1, True, 1.0, '5', [], [5, -1], [5, '6']],
                   **{k: ['12A', {}, {'text': 12}, {'text': ' '}, {'text': 'A\nB'}]
                      for k in ('ncTier', 'hcTier', 'dpTier')}}
        for key, values in invalid.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, key):
                    compact_iidx_charts([valid, sheet('S200', **{key: value})])
        with self.assertRaisesRegex(ValueError, 'songID'):
            compact_iidx_charts([valid], known_song_ids={'S200'})

    def test_textage_invalid_nonempty_bpm_rejects_whole_response(self):
        titles = {'ok': '1,4,0,"","","OK"'}
        for value in ('"0"', '"-1"', '"NaN"', '"Infinity"', '"1e+300"', '"150-120"',
                      '"100001"', '"100000-100001"', '"' + '9' * 400 + '"', '"130junk"', '150'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'BPM.*bad'):
                parse_textage_bpm(*textage(titles, {'ok': '"150"', 'bad': value}))
        self.assertEqual(parse_textage_bpm(*textage(titles, {'ok': '"100000"'}))['by_id']['4'], [100000, 100000])

    def test_textage_id_collision_requires_title_confirmation(self):
        parsed = parse_textage_bpm(*textage({'s': '1,4,0,"","","THE SAFARI"'}, {'s': '"150"'}))
        rows = [song('OtherSong', 'S10'), song('The-Safari', 'S11')]
        sp = compact_iidx_charts([sheet('S10', inGameID=4), sheet('S11', inGameID=[4, 5])])
        other, safari = build_iidx_catalog(rows, sp, {}, parsed)
        self.assertIsNone(other['bpm'])
        self.assertEqual(safari['bpm'], {'min': 150, 'max': 150})

    def test_cross_game_aliases_do_not_inherit_within_a_game(self):
        first, second = (dict(title='Same Track', artist='Same DJ', aliases=[name]) for name in ('甲外号', '乙外号'))
        catalog = {'iidx': [first, second]}
        propagate_cross_game_aliases(catalog)
        self.assertEqual([first['aliases'], second['aliases']], [['甲外号'], ['乙外号']])

    def test_textage_renumbered_feed_uses_unambiguous_titles(self):
        rows = [song(f'Track {i}', f'S{i}') for i in range(21)]
        sp = compact_iidx_charts([sheet(f'S{i}', inGameID=1000 + i) for i in range(21)])
        t = {str(i): f'1,{1000 + (i + 1) % 20},0,"","","Track {i}"' for i in range(20)}
        d = {str(i): f'"{100 + i}"' for i in range(20)}
        built = build_iidx_catalog(rows, sp, {}, parse_textage_bpm(*textage(t, d)))
        self.assertEqual([s['bpm']['min'] for s in built[:20]], list(range(100, 120)))
        self.assertIsNone(built[-1]['bpm'])

    def test_community_aliases_dedupe_globally_by_distinct_title_and_filter_credits(self):
        rows = [song('冥', 'S1', altTitles=['冥社区', '另一首', '交叉重名', 'Amuro', 'Artist B'],
                     searchTerms=['Mei', 'AMURO VS KILLER', 'Killer', '共享罗马音']),
                song('另一首', 'S2', 'Artist B', altTitles=['共享罗马音'], searchTerms=['交叉重名']),
                song('冥', 'S3', 'Artist C', searchTerms=['Mei'])]
        a, b, c = build_iidx_catalog(rows, {}, {}, {}, {'冥': ['冥精选'], 'OTHER': ['误命中']})
        self.assertEqual(a['aliases'], ['冥精选', '冥社区', 'Mei'])
        self.assertEqual(b['aliases'], [])
        self.assertEqual(c['aliases'], ['冥精选', 'Mei'])

    def test_eight_way_bidirectional_idempotent_and_board_isolated(self):
        games = ('maimai', 'chunithm', 'ongeki', 'sdvx', 'jubeat', 'gc', 'taiko', 'iidx')
        c = {game: [dict(title='FLOWER', artist='DJ YOSHITAKA', aliases=[f'外号{i}'], game=game, id=i + 1)]
             for i, game in enumerate(games)}
        c['iidx'].append(dict(title='FLOWER', artist='Different', aliases=['异曲师']))
        c['gc'].append(dict(title='FLOWER', artist='', aliases=['空曲师']))
        propagate_cross_game_aliases(c)
        for g in games:
            self.assertEqual(set(c[g][0]['aliases']), {f'外号{i}' for i in range(8)})
        self.assertEqual(c['iidx'][1]['aliases'], ['异曲师'])
        self.assertEqual(c['gc'][1]['aliases'], ['空曲师'])
        previous = copy.deepcopy(c)
        propagate_cross_game_aliases(c)
        self.assertEqual(c, previous)
        self.assertNotIn('外号7', BoardCatalog(c, 'maimai').by_title)
        self.assertEqual([i['game'] for i in resolve_song_info_cards(c, '外号7', strict=True)], list(games))

    def test_curated_asset_has_65_distinct_titles_and_real_lookup(self):
        path = Path(__file__).resolve().parents[1] / 'assets' / 'otoge_aliases.json'
        curated = json.loads(path.read_text(encoding='utf-8'))['iidx']
        self.assertGreaterEqual(len(curated), 65)
        self.assertTrue(all(any('\u4e00' <= c <= '\u9fff' for c in ''.join(v)) for v in curated.values()))
        info, = build_iidx_catalog([song('冥', 'S100')], {}, {}, {}, curated)
        self.assertIn('冥王', info['aliases'])


class TestIidxIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_refresh_mirrors_compacts_preserves_bad_sources_and_reloads(self):
        payloads = iidx_payloads()
        primary = URLS['tachi_iidx_sp']
        mirror = FALLBACK_URLS['tachi_iidx_sp']
        payloads[mirror] = payloads[primary]
        damaged = [sheet('S100', notecount='2000')]
        payloads[primary] = json.dumps(damaged).encode()
        client = AsyncMock()
        client.fetch_json.return_value = {'songs': []}
        client.fetch_text.return_value = 'Song\tAlias'
        client.fetch_iidx_bytes.side_effect = lambda url: payloads[url]
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            cache = ChumaiCache(Path(root))
            async def refresh():
                return await cache.refresh_all(client, False, False)

            initial = await refresh()
            self.assertTrue(set(IIDX_SOURCES).isdisjoint(initial['errors']))
            calls = [c.args[0] for c in client.fetch_iidx_bytes.await_args_list]
            self.assertEqual([u for u in calls if u in (primary, mirror)], [primary, mirror])
            compact = cache.raw_sources['tachi_iidx_sp']
            self.assertIsInstance(compact, dict)
            self.assertNotIn('isPrimary', json.dumps(compact))
            self.assertNotIn('hashSHA256', json.dumps(compact))
            self.assertEqual(cache.find_song('iidx', 12004)['title'], '冥')
            self.assertEqual(cache.find_song('iidx', 'S100')['title'], '冥')
            self.assertEqual(cache.find_song('iidx', title='冥王')['bpm'], {'min': 66, 'max': 200})
            self.assertEqual(resolve_song_info_cards(cache.catalog, '81004', 'iidx')[0]['title'], '冥')
            snapshot = {k: cache._source_file(k).read_bytes() for k in IIDX_SOURCES}
            memory = copy.deepcopy(cache.raw_sources)
            payloads[mirror] = json.dumps([sheet('S999')]).encode()
            bpm_url = URLS['iidx_textage_data']
            payloads[bpm_url] = payloads[bpm_url].replace(b'\n};', b',\n\'bad\':[' + b'0,' * 11 + b'"100001"]\n};')
            warm = await refresh()
            self.assertTrue({'tachi_iidx_sp', 'iidx_bpm'} <= set(warm['errors']))
            self.assertEqual(snapshot, {k: cache._source_file(k).read_bytes() for k in IIDX_SOURCES})
            self.assertIn('songID', warm['errors']['tachi_iidx_sp'])
            self.assertEqual(memory, cache.raw_sources)
            reloaded = ChumaiCache(Path(root))
            self.assertEqual(reloaded.load_from_disk()['iidx'], 1)
            self.assertEqual(reloaded.catalog['iidx'], cache.catalog['iidx'])
            self.assertFalse(list(Path(root).rglob('*.tmp')))
            payloads[mirror] = b'[]'
            with tempfile.TemporaryDirectory(dir=root) as cold_dir:
                cold = ChumaiCache(Path(cold_dir))
                await cold.refresh_all(client, False, False)
                self.assertNotIn('iidx_bpm', cold.raw_sources)
                info, = resolve_song_info_cards(cold.catalog, '冥', game='iidx')
                self.assertEqual(info['bpm'], '—')
                self.assertEqual([c['type'] for c in info['charts']], ['dp'])

    async def test_network_options(self):
        response = AsyncMock(status=200)
        response.__aenter__.return_value = response
        response.read.return_value = b'payload'
        session = Mock(closed=False, get=Mock(return_value=response))
        client = ChumaiHttpClient(session=session)
        self.assertEqual(await client.fetch_iidx_bytes(URLS['tachi_iidx_sp']), b'payload')
        kwargs = session.get.call_args.kwargs
        self.assertEqual(kwargs['headers']['Accept-Encoding'], 'gzip')
        self.assertEqual(kwargs['headers']['User-Agent'], DEFAULT_HEADERS['User-Agent'])
        self.assertEqual(kwargs['timeout'], aiohttp.ClientTimeout(total=120, connect=20, sock_read=60))
        self.assertTrue(kwargs['auto_decompress'])
        session.get.assert_called_once()

    async def test_retries_transient_iidx_download_failures_once(self):
        url = URLS['tachi_iidx_sp']
        for error in (asyncio.TimeoutError, aiohttp.ClientPayloadError):
            with self.subTest(error=error):
                response = AsyncMock(status=200)
                response.__aenter__.return_value = response
                session = Mock(closed=False, get=Mock(return_value=response))
                client = ChumaiHttpClient(session=session)
                with patch('core.lxns_client.asyncio.sleep', new_callable=AsyncMock) as sleep:
                    response.read.side_effect = [error(), b'payload']
                    self.assertEqual(await client.fetch_iidx_bytes(url), b'payload')
                    self.assertEqual(session.get.call_count, 2)
                    self.assertEqual(session.get.call_args_list[0], session.get.call_args_list[1])
                    self.assertEqual(response.__aexit__.await_count, 2)
                    sleep.assert_awaited_once_with(1)

                    session.get.reset_mock()
                    sleep.reset_mock()
                    response.read.side_effect = [error(), error()]
                    with self.assertRaises(error):
                        await client.fetch_iidx_bytes(url)
                    self.assertEqual(session.get.call_count, 2)
                    sleep.assert_awaited_once_with(1)

    async def test_iidx_timeout_reports_source_and_type_through_plugin_logger(self):
        mod = _load_plugin_main()
        payloads = iidx_payloads()
        sp_urls = {URLS['tachi_iidx_sp'], FALLBACK_URLS['tachi_iidx_sp']}

        async def fetch(url):
            if url in sp_urls:
                raise asyncio.TimeoutError()
            return payloads[url]

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            plugin = mod.ChumaiStatsPlugin.__new__(mod.ChumaiStatsPlugin)
            plugin.config = {'enable_jp_diff': False, 'enable_chunirec_stats': False}
            plugin.cache = mod.ChumaiCache(Path(root))
            plugin.client = AsyncMock()
            plugin.client.fetch_json.return_value = {'songs': []}
            plugin.client.fetch_text.return_value = 'Song\tAlias'
            plugin.client.fetch_iidx_bytes.side_effect = fetch
            with patch.object(mod.logger, 'warning') as warning:
                summary = await plugin._do_refresh()
            self.assertEqual(summary['errors']['tachi_iidx_sp'], 'TimeoutError')
            warning.assert_any_call('otoge_stats: %s', '刷新数据源失败（保留旧缓存）tachi_iidx_sp: TimeoutError')
            self.assertNotIn('tachi_iidx_dp', summary['errors'])

    async def test_no_jacket_sync_or_on_demand_even_if_id_and_art_are_supplied(self):
        session = Mock()
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            catalog = {'iidx': [{'id': 12004, 'image_name': 'fake.png'}]}
            self.assertEqual(await sync_all_jackets(session, root, catalog, games=['IIDX']), {})
            self.assertNotIn('iidx', await sync_all_jackets(session, root, catalog))
            self.assertEqual(await ensure_jackets(session, root, 'iidx', [12004], image_names=['fake.png']), {})
            self.assertEqual(arcade_jacket_url('iidx', 'fake.png'), '')
            self.assertIsNone(resolve_jacket_path(root, 'iidx', 'fake.png', 12004))
            self.assertEqual(list(Path(root).iterdir()), [])
        session.get.assert_not_called()

    async def test_command_and_eight_game_natural_language_route(self):
        for prefix in ('iidx', '二寺', 'beatmania', 'Beatmania IIDX', '2dx', 'bm2dx'):
            self.assertEqual(parse_what_song_query(f'{prefix} 冥是什么歌？'), ('冥', 'iidx'))
        mod = _load_plugin_main()
        plugin = mod.ChumaiStatsPlugin.__new__(mod.ChumaiStatsPlugin)
        games = ('maimai', 'chunithm', 'ongeki', 'sdvx', 'jubeat', 'gc', 'taiko', 'iidx')
        plugin.cache = Mock(data_dir=Path.cwd(), catalog={g: [dict(title='冥', game=g, id='S100')] for g in games})
        plugin._send_temp_card = AsyncMock()
        plugin._ensure_song_info_jacket = AsyncMock()
        event = _StubEvent('sender1', '/iidxinfo 冥')
        self.assertEqual([x async for x in plugin.cmd_iidxinfo(event)], [])
        self.assertEqual(plugin._send_temp_card.await_args.args[2]['game'], 'iidx')
        plugin._send_temp_card.reset_mock()
        event = _StubEvent('sender1', '冥是什么歌')
        event.is_at_or_wake_command = True
        await plugin.on_what_song_query(event)
        plugin._send_temp_card.assert_awaited_once()
        _, renderer, cards, *_ = plugin._send_temp_card.await_args.args
        self.assertEqual(renderer.__name__, 'render_song_info_composite')
        self.assertEqual([c['game'] for c in cards], list(games))
        self.assertTrue(any(cmd.startswith('/iidxinfo') for _, _, entries in _HELP for cmd, _ in entries))


class TestIidxRender(unittest.TestCase):
    def test_badge_and_dynamic_columns_and_ellipsis(self):
        charts = [dict(difficulty=i, type=k, level='12', notecount=2010) for i in range(5)
                  for k in ('sp', 'dp') if (i, k) != (0, 'dp')]
        charts[-2].update(ncTier='12A', hcTier='12S+')
        charts[-1].update(dpTier='12.5 ' * 100)
        info = dict(game='iidx', title='冥' * 200, artist='DJ' * 200, display_version='12', version='12 HAPPY SKY',
                    category='HUMAN SEQUENCER ' * 25, id='S100', bpm='66–200', charts=charts, aliases=['冥王'])
        self.assertEqual([r['difficulty_name'] for r in render._iidx_rows(charts)], list(IIDX_DIFFICULTIES))
        self.assertEqual(render._song_info_layout(info)[0], 78)
        self.assertEqual(iidx_generation('12')[:3], ('12th STYLE', 'HAPPY SKY', '12 HAPPY SKY'))
        self.assertEqual(iidx_generation('34')[1], 'ZINRAI')
        self.assertEqual(iidx_generation('sub')[1], 'substream')
        self.assertEqual(iidx_generation('inf')[1], 'INFINITAS')
        self.assertNotEqual(iidx_generation('31')[3], iidx_generation('32')[3])
        texts = []
        real = render._Card.centered_text

        def capture(card, box, value, size, **kwargs):
            texts.append((box, value, size))
            return real(card, box, value, size, **kwargs)

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root, \
             patch.object(render._Card, 'centered_text', autospec=True, side_effect=capture), \
             patch.object(render, 'resolve_jacket_path') as jacket:
            path = render.render_song_info_card(info, Path(root), Path(root))
            with Image.open(path) as img:
                self.assertEqual(img.width, 2880)
                self.assertEqual(img.format, 'PNG')
            jacket.assert_not_called()
        values = [v for _, v, _ in texts]
        for value in ('12th STYLE', 'HAPPY SKY', 'IIDX', 'SP ★12 · DP ★12', 'SP 定级', 'DP 定级', '12A / 12S+', '—'):
            self.assertIn(value, values)
        for value in ('NO JACKET', '暂无曲绘'):
            self.assertNotIn(value, values)
        self.assertTrue(any(v.startswith('12.5') and v.endswith('...') for v in values))
        shell = Mock()
        for removed in (('dpTier',), ('ncTier', 'hcTier', 'dpTier')):
            cols = render._draw_column_headers(shell, 'iidx', 128, dict(charts=[{k: v for k, v in c.items() if k not in removed} for c in charts]))
            self.assertEqual(list(cols), ['diff', 'sp_level', 'sp_notes', *(['sp_tier'] if len(removed) == 1 else []),
                                          'dp_level', 'dp_notes'])

    def test_eight_cards_save_one_composite(self):
        games = ('maimai', 'chunithm', 'ongeki', 'sdvx', 'jubeat', 'gc', 'taiko', 'iidx')
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as root:
            root = Path(root)
            # Exercise the real layout/composite encoder without repainting the seven unrelated themes.
            def card(info, *_):
                return Mock(image=Image.new('RGB', (2880, render._song_info_layout(info)[-1] * 2), 'white'))
            with patch.object(render, '_draw_song_info_card', side_effect=card) as draw:
                out = render.render_song_info_composite([dict(game=g, title='冥') for g in games], root)
            self.assertEqual([c.args[0]['game'] for c in draw.call_args_list], list(games))
            self.assertEqual(list(root.iterdir()), [out])
            with Image.open(out) as img:
                self.assertEqual(img.format, 'PNG')
                self.assertEqual(img.width, 2952)
                self.assertGreater(img.height, 8000)
