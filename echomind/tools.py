"""实验6 · 工具层：Schema、参数校验、权限边界、超时与执行结果。

设计原则：
- 只有 ToolRegistry 中注册的工具可以被调用，模型不能生成任意函数名或命令；
- 每个工具都要先通过 Schema 校验，再执行；
- 读工具与写工具分离；save_playlist 必须人工确认；
- 工具超时只停止等待，不宣称后台线程已经被强制终止。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .catalog import Catalog
from .textutil import (
    GENRE_SYNONYMS, GENRES, LANG_SYNONYMS, LANGS, MOOD_SYNONYMS, MOODS,
    SCENE_SYNONYMS, SCENES, normalize_lang, normalize_tag,
)


class ToolError(ValueError):
    """工具参数或业务校验失败。code 供模型/日志识别。"""

    def __init__(self, code: str, message: str, field: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict
    handler: Callable[[dict], dict]
    read_only: bool = True
    requires_confirmation: bool = False
    timeout: float = 5.0
    affects_data: str = "无"

    def public_schema(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
            "read_only": self.read_only,
            "requires_confirmation": self.requires_confirmation,
            "timeout_ms": int(self.timeout * 1000),
            "affects_data": self.affects_data,
        }


class ToolRegistry:
    """白名单工具注册表：模型只能通过 here 注册的名称调用工具。"""

    def __init__(self, catalog: Catalog, playlists_path: Path, *, search_timeout: float = 5.0,
                 stats_timeout: float = 5.0, save_timeout: float = 5.0):
        self.catalog = catalog
        self.playlists_path = Path(playlists_path)
        self._lock = threading.Lock()
        self.specs: dict[str, ToolSpec] = {}
        self._register(ToolSpec(
            name="search_songs",
            description="按情绪/场景/风格/语种/能量区间检索虚构曲库，返回候选歌曲 id 与元数据。只读，不修改文件。",
            parameters={
                "type": "object",
                "properties": {
                    "moods": {"type": "array", "items": {"type": "string", "enum": MOODS},
                              "maxItems": 6, "description": "情绪标签，可省略"},
                    "scenes": {"type": "array", "items": {"type": "string", "enum": SCENES},
                               "maxItems": 6, "description": "场景标签，可省略"},
                    "genres": {"type": "array", "items": {"type": "string", "enum": GENRES},
                               "maxItems": 4, "description": "风格标签，可省略"},
                    "lang": {"type": "string", "enum": ["any"] + LANGS, "description": "语种"},
                    "energy_min": {"type": "integer", "minimum": 0, "maximum": 100, "default": 0},
                    "energy_max": {"type": "integer", "minimum": 0, "maximum": 100, "default": 100},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 12, "default": 6},
                },
                "required": [],
                "additionalProperties": False,
            },
            handler=self._search_songs,
            read_only=True,
            timeout=search_timeout,
        ))
        self._register(ToolSpec(
            name="playlist_stats",
            description="对一组歌曲 id 计算数量、平均能量、BPM 范围、歌手/风格分布与每歌手最大数量。只读。",
            parameters={
                "type": "object",
                "properties": {
                    "song_ids": {"type": "array", "items": {"type": "string", "minLength": 1},
                                 "minItems": 1, "maxItems": 12},
                },
                "required": ["song_ids"],
                "additionalProperties": False,
            },
            handler=self._playlist_stats,
            read_only=True,
            timeout=stats_timeout,
        ))
        self._register(ToolSpec(
            name="save_playlist",
            description="把歌单写入 data/saved_playlists.json。写操作，执行前必须由用户确认；相同标题+歌曲重复调用幂等。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "minLength": 1, "maxLength": 40},
                    "song_ids": {"type": "array", "items": {"type": "string", "minLength": 1},
                                 "minItems": 4, "maxItems": 12},
                    "overwrite": {"type": "boolean", "default": False},
                },
                "required": ["title", "song_ids"],
                "additionalProperties": False,
            },
            handler=self._save_playlist,
            read_only=False,
            requires_confirmation=True,
            timeout=save_timeout,
            affects_data="data/saved_playlists.json（追加或按标题覆盖）",
        ))

        self._register(ToolSpec(
            name="submit_result",
            description="提交最终回答与歌单 id，结束任务；Harness 会检查 id 是否来自 search_songs。",
            parameters={
                "type": "object",
                "properties": {
                    "answer": {"type": "string", "minLength": 1, "maxLength": 800},
                    "song_ids": {"type": "array", "items": {"type": "string", "minLength": 1},
                                 "minItems": 4, "maxItems": 8},
                },
                "required": ["answer", "song_ids"],
                "additionalProperties": False,
            },
            handler=self._submit_result,
            read_only=True,
            timeout=1.0,
        ))

    def _register(self, spec: ToolSpec) -> None:
        if spec.name in self.specs:
            raise ValueError("重复的工具名：" + spec.name)
        self.specs[spec.name] = spec

    def schemas(self) -> list[dict]:
        return [spec.public_schema() for spec in self.specs.values()]

    def native_schemas(self) -> list[dict]:
        """OpenAI tools 格式；只暴露 function name/description/parameters。"""
        return [
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": spec.parameters,
                },
            }
            for spec in self.specs.values()
        ]

    # ---------------- Schema 校验 ----------------
    def validate(self, name: str, arguments: Any) -> tuple[ToolSpec, dict]:
        spec = self.specs.get(name)
        if spec is None:
            raise ToolError("unknown_tool", f"工具 {name!r} 不在允许列表内", "tool")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise ToolError("invalid_arguments", "arguments 必须是 JSON 对象", "arguments")
        schema = spec.parameters
        props = schema.get("properties", {})
        required = schema.get("required", [])
        unknown = [k for k in arguments if k not in props]
        if unknown and not schema.get("additionalProperties", False):
            raise ToolError("invalid_arguments", "不允许多余字段：" + ", ".join(unknown), unknown[0])
        missing = [k for k in required if k not in arguments]
        if missing:
            raise ToolError("missing_argument", "缺少必填字段：" + ", ".join(missing), missing[0])
        normalized: dict[str, Any] = {}
        for key, definition in props.items():
            if key not in arguments:
                if "default" in definition:
                    normalized[key] = definition["default"]
                continue
            normalized[key] = self._validate_value(key, arguments[key], definition)
        return spec, normalized

    def _validate_value(self, key: str, value: Any, definition: dict) -> Any:
        typ = definition.get("type")
        if typ == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ToolError("invalid_arguments", f"{key} 必须是整数", key)
            if "minimum" in definition and value < definition["minimum"]:
                raise ToolError("out_of_range", f"{key} 不能小于 {definition['minimum']}", key)
            if "maximum" in definition and value > definition["maximum"]:
                raise ToolError("out_of_range", f"{key} 不能大于 {definition['maximum']}", key)
            return value
        if typ == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ToolError("invalid_arguments", f"{key} 必须是数字", key)
            return value
        if typ == "boolean":
            if not isinstance(value, bool):
                raise ToolError("invalid_arguments", f"{key} 必须是布尔值", key)
            return value
        if typ == "string":
            if not isinstance(value, str):
                raise ToolError("invalid_arguments", f"{key} 必须是字符串", key)
            value = value.strip()
            if len(value) < definition.get("minLength", 0):
                raise ToolError("invalid_arguments", f"{key} 太短", key)
            if "maxLength" in definition and len(value) > definition["maxLength"]:
                raise ToolError("invalid_arguments", f"{key} 太长", key)
            if "enum" in definition and value not in definition["enum"]:
                raise ToolError("invalid_arguments", f"{key} 必须是：{', '.join(definition['enum'])}", key)
            return value
        if typ == "array":
            # 原生工具调用常把单值写成字符串；单值自动包装为数组，
            # 但仍然逐个校验，不能绕过元素约束。
            if isinstance(value, str):
                value = [value]
            if not isinstance(value, list):
                raise ToolError("invalid_arguments", f"{key} 必须是数组", key)
            if len(value) < definition.get("minItems", 0):
                raise ToolError("invalid_arguments", f"{key} 至少需要 {definition['minItems']} 项", key)
            if "maxItems" in definition and len(value) > definition["maxItems"]:
                raise ToolError("invalid_arguments", f"{key} 最多 {definition['maxItems']} 项", key)
            item_def = definition.get("items", {})
            out = [self._validate_value(f"{key}[{i}]", item, item_def) for i, item in enumerate(value)]
            if len(out) != len(set(out)):
                raise ToolError("invalid_arguments", f"{key} 不能包含重复项", key)
            return out
        return value

    # ---------------- 预览与执行 ----------------
    def preview(self, name: str, arguments: dict) -> dict:
        spec = self.specs.get(name)
        if spec is None:
            raise ToolError("unknown_tool", f"工具 {name!r} 不在允许列表内", "tool")
        if name == "save_playlist":
            existing = self._load_playlists_safe()
            title = arguments.get("title", "")
            same_title = [p for p in existing if p.get("title") == title]
            return {
                "tool": name,
                "summary": f"将把 {len(arguments.get('song_ids', []))} 首歌保存为《{title}》",
                "impact": f"写入 {self.playlists_path.relative_to(self.playlists_path.parent.parent)}；"
                          f"当前文件共 {len(existing)} 条，同标题 {len(same_title)} 条；"
                          f"overwrite={bool(arguments.get('overwrite', False))}",
                "requires_confirmation": True,
            }
        return {
            "tool": name,
            "summary": f"执行只读工具 {name}",
            "impact": "不修改文件",
            "requires_confirmation": False,
        }

    def call(self, name: str, arguments: Any) -> dict:
        started = time.perf_counter()
        try:
            spec, normalized = self.validate(name, arguments)
        except ToolError as exc:
            return self._error_result(name, exc.code, exc.message, exc.field, started)
        if spec.name == "save_playlist" and not spec.read_only:
            # 真正的确认由 Harness 在 call 之前完成；这里不执行。
            pass
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="echomind-tool")
        future = pool.submit(spec.handler, normalized)
        try:
            result = future.result(timeout=spec.timeout)
            return {
                "ok": True,
                "tool": name,
                "arguments": normalized,
                "result": result,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
                "cancelled": False,
            }
        except FutureTimeoutError:
            future.cancel()
            return {
                **self._error_result(name, "tool_timeout",
                                     f"{name} 超过 {spec.timeout:g}s 未返回；已停止等待，后台线程不保证已终止",
                                     "", started),
                "timed_out": True,
                "cancelled": False,
            }
        except ToolError as exc:
            return self._error_result(name, exc.code, exc.message, exc.field, started)
        except Exception as exc:  # noqa: BLE001
            return self._error_result(name, "tool_exception", f"{type(exc).__name__}: {exc}", "", started)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _error_result(name: str, code: str, message: str, field: str, started: float) -> dict:
        return {
            "ok": False,
            "tool": name,
            "error": {"code": code, "message": message, "field": field},
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }

    # ---------------- 工具实现 ----------------
    def _search_songs(self, args: dict) -> dict:
        moods = self._normalize_filter(args.get("moods"), MOODS, MOOD_SYNONYMS, "moods")
        scenes = self._normalize_filter(args.get("scenes"), SCENES, SCENE_SYNONYMS, "scenes")
        genres = self._normalize_filter(args.get("genres"), GENRES, GENRE_SYNONYMS, "genres")
        lang_raw = args.get("lang", "any")
        lang = normalize_lang(lang_raw, "any")
        if lang_raw not in ("any", None, "") and lang == "any":
            raise ToolError("invalid_arguments", "lang 只能是 any/华语/英语/纯音乐", "lang")
        energy_min = int(args.get("energy_min", 0))
        energy_max = int(args.get("energy_max", 100))
        if energy_min > energy_max:
            raise ToolError("invalid_arguments", "energy_min 不能大于 energy_max", "energy_min")
        limit = int(args.get("limit", 6))

        profile = {
            "moods": moods, "scenes": scenes, "genres": genres, "lang": lang,
            "energy": (energy_min + energy_max) / 2, "tempo": None, "keywords": [],
        }
        scored = self.catalog.search(profile, limit=len(self.catalog.songs))
        filtered = [s for s in scored if energy_min <= s["energy"] <= energy_max]
        picked = filtered[:limit]
        if not picked:
            raise ToolError("no_results", "当前筛选没有候选歌曲，请放宽情绪/场景/能量条件")
        songs = []
        for s in picked:
            songs.append({
                "id": s["id"], "title": s["title"], "artist": s["artist"],
                "genre": s["genre"], "energy": s["energy"], "tempo": s["tempo"],
                "lang": s["lang"], "moods": s["moods"], "scenes": s["scenes"],
                "score": round(float(s["_score"]), 1), "reasons": s.get("reasons", []),
            })
        return {
            "count": len(songs),
            "total_matched": len(filtered),
            "filters": {"moods": moods, "scenes": scenes, "genres": genres, "lang": lang,
                        "energy_min": energy_min, "energy_max": energy_max, "limit": limit},
            "songs": songs,
        }

    @staticmethod
    def _normalize_filter(raw: Any, canonical: list[str], synonyms: dict, field: str) -> list[str]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ToolError("invalid_arguments", f"{field} 必须是数组", field)
        out: list[str] = []
        for item in raw:
            tag = normalize_tag(item, canonical, synonyms)
            if not tag:
                raise ToolError("invalid_arguments", f"{field} 含未知标签：{item!r}", field)
            if tag not in out:
                out.append(tag)
        return out

    def _playlist_stats(self, args: dict) -> dict:
        ids = args["song_ids"]
        songs = []
        missing = []
        for song_id in ids:
            song = self.catalog.by_id(song_id)
            if not song:
                missing.append(song_id)
            else:
                songs.append(song)
        if missing:
            raise ToolError("unknown_song", "曲库中不存在：" + ", ".join(missing), "song_ids")
        energies = [s["energy"] for s in songs]
        bpms = [s["tempo"] for s in songs]
        artists = Counter(s["artist"] for s in songs)
        genres = Counter(s["genre"] for s in songs)
        return {
            "count": len(songs),
            "avg_energy": round(sum(energies) / len(energies), 1),
            "energy_min": min(energies),
            "energy_max": max(energies),
            "bpm_min": min(bpms),
            "bpm_max": max(bpms),
            "artists": len(artists),
            "max_per_artist": max(artists.values()),
            "artist_counts": dict(artists),
            "genres": dict(genres),
            "song_ids": ids,
        }

    def _submit_result(self, args: dict) -> dict:
        return {"accepted": True, "answer": args["answer"], "song_ids": args["song_ids"]}

    def _save_playlist(self, args: dict) -> dict:
        title = args["title"]
        ids = args["song_ids"]
        overwrite = bool(args.get("overwrite", False))
        missing = [song_id for song_id in ids if not self.catalog.by_id(song_id)]
        if missing:
            raise ToolError("unknown_song", "曲库中不存在：" + ", ".join(missing), "song_ids")
        digest = hashlib.sha1((title + "|" + ",".join(ids)).encode("utf-8")).hexdigest()[:10]
        playlist_id = "pl_" + digest
        with self._lock:
            existing = self._load_playlists()
            same_id = next((p for p in existing if p.get("id") == playlist_id), None)
            if same_id:
                return {"created": False, "existing": True, "playlist_id": playlist_id,
                        "title": title, "count": len(existing), "path": str(self.playlists_path)}
            same_title = [p for p in existing if p.get("title") == title]
            if same_title and not overwrite:
                raise ToolError("conflict", f"标题《{title}》已存在；如要覆盖请传 overwrite=true", "title")
            now = datetime.now().astimezone().isoformat(timespec="seconds")
            record = {"id": playlist_id, "title": title, "song_ids": ids,
                      "created_at": now, "updated_at": now}
            if same_title and overwrite:
                existing = [p for p in existing if p.get("title") != title]
                record["created_at"] = same_title[0].get("created_at", now)
            existing.append(record)
            self._write_playlists(existing)
            return {"created": True, "existing": False, "playlist_id": playlist_id,
                    "title": title, "count": len(existing), "path": str(self.playlists_path),
                    "overwritten": bool(same_title)}

    def _load_playlists_safe(self) -> list[dict]:
        try:
            return self._load_playlists()
        except ToolError:
            return []

    def _load_playlists(self) -> list[dict]:
        if not self.playlists_path.exists():
            return []
        try:
            raw = json.loads(self.playlists_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ToolError("storage_error", "歌单文件损坏或不可读：" + str(exc)) from exc
        if not isinstance(raw, list):
            raise ToolError("storage_error", "歌单文件必须是数组")
        return [p for p in raw if isinstance(p, dict)]

    def _write_playlists(self, playlists: list[dict]) -> None:
        self.playlists_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.playlists_path.with_suffix(self.playlists_path.suffix + ".tmp")
        temp.write_text(json.dumps(playlists, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, self.playlists_path)
