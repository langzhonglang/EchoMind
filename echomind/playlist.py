"""从候选歌曲构建歌单：多样性约束、匹配度映射与结构统计。"""
from __future__ import annotations

import math
from collections import Counter
from typing import Any

from .textutil import clamp


def build_playlist(profile: dict, candidates: list[dict], count: int = 8) -> dict:
    if not candidates:
        return {"tracks": [], "stats": {}, "constraints": {}}

    count = int(clamp(count or 8, 1, min(12, len(candidates))))
    max_per_artist = 2
    max_per_genre = max(3, math.ceil(count * 0.375))

    pool = [dict(c) for c in candidates]
    picked: list[dict] = []
    artist_used: Counter[str] = Counter()
    genre_used: Counter[str] = Counter()

    while len(picked) < count and pool:
        best_idx = 0
        best_val = float("-inf")
        for idx, song in enumerate(pool):
            value = float(song.get("_score", 0))
            a_used = artist_used[song["artist"]]
            g_used = genre_used[song["genre"]]
            value -= a_used * 20
            value -= g_used * 6
            if a_used >= max_per_artist:
                value -= 999
            if g_used >= max_per_genre:
                value -= 60
            if value > best_val:
                best_val = value
                best_idx = idx

        chosen = pool.pop(best_idx)
        picked.append(chosen)
        artist_used[chosen["artist"]] += 1
        genre_used[chosen["genre"]] += 1

    # 展示匹配度：58–99 且单调不增，避免“下面一首更高”的矛盾观感
    prev = 100
    for track in picked:
        match = int(clamp(round(45 + float(track.get("_score", 0)) * 0.46), 58, 99))
        match = min(match, prev)
        prev = match
        track["match"] = match
        track["reasons"] = (track.get("reasons") or [])[:3]
        if not track["reasons"]:
            track["reasons"] = ["与本次画像的综合特征接近"]

    energies = [t["energy"] for t in picked]
    stats = {
        "count": len(picked),
        "avg_match": round(sum(t["match"] for t in picked) / len(picked), 1),
        "avg_energy": round(sum(energies) / len(energies), 1),
        "energy_min": min(energies),
        "energy_max": max(energies),
        "artists": len({t["artist"] for t in picked}),
        "genres": len({t["genre"] for t in picked}),
        "max_per_artist": max(artist_used.values()) if artist_used else 0,
        "energy_arc": "平稳" if max(energies) - min(energies) <= 20 else "起伏",
    }
    constraints = {
        "max_per_artist": max_per_artist,
        "max_per_genre": max_per_genre,
        "artist_ok": stats["max_per_artist"] <= max_per_artist,
        "match_monotonic": all(picked[i]["match"] >= picked[i + 1]["match"] for i in range(len(picked) - 1)),
    }
    return {"tracks": picked, "stats": stats, "constraints": constraints}


def playlist_text(tracks: list[dict], title: str = "EchoMind 歌单") -> str:
    lines = [title, f"共 {len(tracks)} 首", "-" * 28]
    for i, t in enumerate(tracks, 1):
        lines.append(f"{i}. {t['title']} - {t['artist']}  [{t.get('match', 0)}%]  {t['genre']}")
        if t.get("reasons"):
            lines.append("   理由：" + " / ".join(t["reasons"][:2]))
    return "\n".join(lines)


def public_playlist(result: dict) -> dict:
    tracks = []
    for t in result.get("tracks", []):
        item = {k: t[k] for k in (
            "id", "title", "artist", "album", "duration", "genre", "moods", "scenes",
            "energy", "tempo", "era", "lang", "c1", "c2", "match", "reasons", "note",
        ) if k in t}
        tracks.append(item)
    return {"tracks": tracks, "stats": result.get("stats", {}), "constraints": result.get("constraints", {})}
