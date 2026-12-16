"""Minimal public payloads for the seven-game cache tests."""
import json

from core.lxns_client import SEGA_TACHI_SOURCES, URLS


def arcade_song(title, difficulty, level, *, artist="Artist", image="song.png", **sheet):
    return {"songId": title, "title": title, "artist": artist, "imageName": image,
            "sheets": [{"type": "std", "difficulty": difficulty, "level": level, **sheet}]}


def extra_payloads(*, sega_titles=None):
    jb = arcade_song("Evans", "extreme", "10.6", image="evans.gif")
    jb2 = arcade_song("Evans [ 2 ]", "extreme", "10.4", image="evans2.gif", type="v2")
    gc = arcade_song("Got more raves?", "extra", "15", image="song.jpg")
    gc.update(version="DIAMOND GALAXY", category="オリジナル", bpm=266, releaseDate="2020-04-09")
    keyed = {
        "arcade_sdvx": {"songs": [arcade_song("Black Emperor", "maximum", "20.9", regions={"jp": True})]},
        "arcade_jubeat": {"songs": [jb, jb2]},
        "arcade_gc": {"songs": [gc]},
        "arcade_taiko": {"songs": [arcade_song("第六天魔王", "oni", "★9", image="default-cover.png")]},
        "tachi_sdvx": [{"title": "Black Emperor", "artist": "Artist", "data": {"displayVersion": "exceed"},
                        "searchTerms": ["黑皇", "Artist", "老婆", "a" * 33], "altTitles": ["Kuro Emperor"]}],
        "tachi_jubeat": [{"title": "Evans", "artist": "Artist", "data": {"displayVersion": "ripples"},
                          "altTitles": ["Evans Community"], "searchTerms": ["伊凡斯"]}],
        "taiko_wiki": [{"title": "第六天魔王", "artists": ["Artist"], "songNo": "100", "genre": ["namco"],
                        "titleZhCN": "六天魔王", "titleEn": "Dairokuten Maou", "aliasEn": "Sixth Heaven",
                        "romaji": "Dai Rokuten", "bpm": {"min": 250, "max": 300}, "version": ["NAC"],
                        "courses": {"oni": {"level": 10, "maxCombo": 1200, "maxDensity": 7.5, "isBranched": 1},
                                    "ura": {"level": 10, "maxCombo": 1500, "maxDensity": 8, "isBranched": 0}}},
                       {"title": "Wiki Exclusive", "songNo": "101", "courses": {"easy": {"level": 3}}}],
        "taiko_ese_aliases": {"Dairokuten Maou": {"alias": ["魔王六", "儿歌"], "path": "not a jacket"}},
    }
    return {**{URLS[key]: payload for key, payload in keyed.items()}, **sega_payloads(sega_titles)}


def sega_payloads(titles=None):
    """Minimal Tachi song/chart pair for each SEGA game."""
    payloads = {}
    for idx, (game, (songs_key, charts_key)) in enumerate(SEGA_TACHI_SOURCES.items(), 1):
        sid = f"S{idx}"
        title = (titles or {}).get(game, f"SEGA Fixture {game}")
        payloads[URLS[songs_key]] = [{"id": sid, "title": title, "artist": "Artist"}]
        data = {"inGameID": idx}
        if game == "ongeki":
            data["maxPlatScore"] = 2000
        payloads[URLS[charts_key]] = [{"songID": sid, "difficulty": "MASTER", "isPrimary": True, "data": data}]
    return payloads


def iidx_payloads():
    def sheet(**data):
        return {"songID": "S100", "isPrimary": True, "difficulty": "ANOTHER", "level": "12",
                "data": {"inGameID": [12004, 81004], "notecount": 2000, "hashSHA256": "discard", **data}}

    keyed = {
        "tachi_iidx": [{"id": "S100", "title": "冥", "artist": "Amuro vs Killer", "altTitles": ["Mei"],
                        "data": {"displayVersion": "12", "genre": "HUMAN SEQUENCER"}}],
        "tachi_iidx_sp": [sheet(ncTier={"text": "12A"}, hcTier={"text": "12S+"})],
        "tachi_iidx_dp": [sheet(dpTier={"text": "12.5"})],
    }
    return {**{URLS[key]: json.dumps(data).encode() for key, data in keyed.items()},
            URLS["iidx_textage_titles"]: "titletbl={\n'mei':[12,12004,0,\"\",\"\",\"冥\"]\n};".encode("cp932"),
            URLS["iidx_textage_data"]: b"datatbl={\n'mei':[0,0,0,0,0,0,0,0,0,0,0,\"66-200\"]\n};"}
