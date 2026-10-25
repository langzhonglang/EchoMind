"""曲库加载、校验与确定性候选打分。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .textutil import clamp, safe_float, safe_int


REQUIRED_STRINGS = ("id", "title", "artist", "album", "genre", "lang")
REQUIRED_NUMBERS = ("duration", "energy", "tempo")


def validate_song(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    for key in REQUIRED_STRINGS:
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            return None
    for key in REQUIRED_NUMBERS:
        if not isinstance(raw.get(key), (int, float)):
            return None
    if raw["duration"] <= 0 or not (0 <= raw["energy"] <= 100) or raw["tempo"] <= 0:
        return None
    if not isinstance(raw.get("moods"), list) or not isinstance(raw.get("scenes"), list):
        return None
    return {
        "id": raw["id"].strip(),
        "title": raw["title"].strip(),
        "artist": raw["artist"].strip(),
        "album": raw["album"].strip(),
        "duration": int(raw["duration"]),
        "genre": raw["genre"].strip(),
        "moods": [str(x) for x in raw["moods"] if str(x).strip()],
        "scenes": [str(x) for x in raw["scenes"] if str(x).strip()],
        "energy": int(raw["energy"]),
        "tempo": int(raw["tempo"]),
        "era": str(raw.get("era", "")),
        "lang": raw["lang"].strip(),
        "c1": str(raw.get("c1", "#6c5ce7")),
        "c2": str(raw.get("c2", "#00d2ff")),
    }


class Catalog:
    def __init__(self, path: Path):
        self.path = path
        self.songs: list[dict] = []
        self.stats = {"total": 0, "usable": 0, "skipped": 0, "deduped": 0}
        self.reload()

    def reload(self) -> None:
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("songs.json 必须是数组")
        valid: list[dict] = []
        seen: set[str] = set()
        deduped = 0
        for item in raw:
            song = validate_song(item)
            if not song:
                continue
            if song["id"] in seen:
                deduped += 1
                continue
            seen.add(song["id"])
            valid.append(song)
        if not valid:
            raise ValueError("曲库没有合法记录")
        self.songs = valid
        self.stats = {
            "total": len(raw),
            "usable": len(valid),
            "skipped": len(raw) - len(valid) - deduped,
            "deduped": deduped,
        }

    def by_id(self, song_id: str) -> dict | None:
        for song in self.songs:
            if song["id"] == song_id:
                return song
        return None

    def search(self, profile: dict, limit: int = 24, variation: float = 0.0) -> list[dict]:
        scored: list[dict] = []
        for song in self.songs:
            score, reasons = score_song(song, profile)
            if variation:
                # 稳定伪随机扰动，只影响分数接近的候选，用于“换一批”
                h = 2166136261
                for ch in song["id"] + "#" + str(variation):
                    h ^= ord(ch)
                    h = (h * 16777619) & 0xFFFFFFFF
                score += ((h % 1000) / 1000.0) * 5
            item = dict(song)
            item["_score"] = score
            item["reasons"] = reasons[:3] or ["声学特征与本次画像接近"]
            scored.append(item)
        scored.sort(key=lambda x: (-x["_score"], x["id"]))
        return scored[:limit]


def score_song(song: dict, profile: dict) -> tuple[float, list[str]]:
    """与实验4的规则打分保持可解释的一致性，并补充数字证据。"""
    score = 34.0
    reasons: list[str] = []

    moods = profile.get("moods") or []
    scenes = profile.get("scenes") or []
    genres = profile.get("genres") or []
    lang = profile.get("lang") or "any"
    energy = clamp(safe_float(profile.get("energy"), 50), 0, 100)
    tempo = profile.get("tempo")

    mood_hits = [m for m in song["moods"] if m in moods]
    if mood_hits:
        score += min(len(mood_hits), 2) * 15
        reasons.append("情绪命中 " + "/".join(mood_hits[:2]))

    scene_hits = [s for s in song["scenes"] if s in scenes]
    if scene_hits:
        score += min(len(scene_hits), 2) * 13
        reasons.append("场景适配 " + "/".join(scene_hits[:2]))

    if song["genre"] in genres:
        score += 11
        reasons.append("风格 " + song["genre"])

    e_diff = abs(song["energy"] - energy)
    score += 24 * (1 - e_diff / 110)
    if e_diff <= 12:
        reasons.append(f"能量 {song['energy']} 接近目标 {round(energy)}")

    if lang != "any":
        if song["lang"] == lang:
            score += 7
            reasons.append("语种 " + song["lang"])
        else:
            score -= 6

    if tempo == "slow" and song["tempo"] <= 92:
        score += 5
        reasons.append(f"节奏舒缓 {song['tempo']} BPM")
    if tempo == "fast" and song["tempo"] >= 118:
        score += 5
        reasons.append(f"节奏带感 {song['tempo']} BPM")

    # 文本词命中作为弱信号，避免模型识别出的词完全丢失
    keywords = profile.get("keywords") or []
    haystack = (song["title"] + " " + song["artist"] + " " + song["genre"] + " " + " ".join(song["moods"] + song["scenes"])).lower()
    kw_hits = [k for k in keywords if k and k.lower() in haystack]
    if kw_hits:
        score += min(len(kw_hits), 3) * 3
        reasons.append("文本相关 " + "/".join(kw_hits[:2]))

    return score, reasons


def to_public_track(track: dict) -> dict:
    keys = [
        "id", "title", "artist", "album", "duration", "genre", "moods", "scenes",
        "energy", "tempo", "era", "lang", "c1", "c2", "match", "reasons", "note",
    ]
    return {k: track[k] for k in keys if k in track}
