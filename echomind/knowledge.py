"""知识库：Markdown 载入、按标题/长度切分、BM25 + 哈希向量混合检索。"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from .textutil import cosine, hash_token, tokenize, truncate

EMBED_DIM = 768
MAX_CHARS = 320
OVERLAP = 0


def _parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    meta: dict[str, str] = {}
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].splitlines():
                if ":" in line:
                    key, value = line.split(":", 1)
                    meta[key.strip()] = value.strip()
            return meta, parts[2].strip()
    return meta, text.strip()


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？!?；;])\s*", text)
    return [p.strip() for p in parts if p.strip()]


def _chunk_text(text: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP) -> list[str]:
    """按句子打包，超长时带重叠切分；尽量不切断关键句。"""
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    sentences: list[str] = []
    for paragraph in text.split("\n\n"):
        sentences.extend(_split_sentences(paragraph.replace("\n", " ")))
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if len(sentence) > max_chars:
            if current:
                chunks.append(current.strip())
                current = ""
            start = 0
            while start < len(sentence):
                end = min(len(sentence), start + max_chars)
                chunks.append(sentence[start:end])
                if end == len(sentence):
                    break
                start = max(end - overlap, start + 1)
            continue
        if current and len(current) + 1 + len(sentence) > max_chars:
            chunks.append(current.strip())
            tail = current[-overlap:] if overlap and len(current) > overlap else ""
            current = (tail + sentence).strip()
        else:
            current = (current + " " + sentence).strip() if current else sentence
    if current.strip():
        chunks.append(current.strip())
    return chunks


class KnowledgeBase:
    def __init__(self, directory: Path, index_path: Path):
        self.directory = directory
        self.index_path = index_path
        self.chunks: list[dict] = []
        self.df: Counter[str] = Counter()
        self.idf: dict[str, float] = {}
        self.avg_len = 1.0
        self.vectors: list[list[float]] = []
        self.stats: dict[str, Any] = {}
        self.reload()

    # ---------------- 构建 ----------------
    def build_index(self) -> list[dict]:
        chunks: list[dict] = []
        for path in sorted(self.directory.glob("*.md")):
            raw = path.read_text(encoding="utf-8")
            meta, body = _parse_front_matter(raw)
            doc_id = meta.get("id") or path.stem
            doc_title = meta.get("title") or path.stem
            body = re.sub(r"^#\s+.*\n?", "", body, count=1).strip()
            sections = re.split(r"\n(?=##\s+)", body)
            chunk_no = 0
            for sec_index, section in enumerate(sections):
                section = section.strip()
                if not section:
                    continue
                heading_match = re.match(r"##\s+(.+)", section)
                heading = heading_match.group(1).strip() if heading_match else "正文"
                section_body = re.sub(r"^##\s+.+\n?", "", section, count=1).strip()
                for piece in _chunk_text(section_body):
                    chunk_no += 1
                    chunks.append({
                        "chunk_id": f"{doc_id}#{chunk_no:02d}",
                        "doc_id": doc_id,
                        "doc_title": doc_title,
                        "section": heading,
                        "text": piece,
                        "char_count": len(piece),
                        "source": meta.get("source", "EchoMind 策展规范"),
                        "license": meta.get("license", "课程实验使用"),
                        "updated": meta.get("updated", ""),
                        "path": path.name,
                        "section_index": sec_index,
                    })
        return chunks

    def reload(self, rebuild: bool = False) -> None:
        if rebuild or not self.index_path.exists():
            chunks = self.build_index()
            payload = {"version": 2, "max_chars": MAX_CHARS, "overlap": OVERLAP, "chunks": chunks}
            self.index_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            payload = json.loads(self.index_path.read_text(encoding="utf-8"))
            chunks = payload.get("chunks", [])

        self.chunks = [c for c in chunks if c.get("text")]
        self.df = Counter()
        self.vectors = []
        lengths = []
        for chunk in self.chunks:
            tokens = tokenize(chunk["text"] + " " + chunk["section"] + " " + chunk["doc_title"])
            chunk["_tokens"] = tokens
            lengths.append(len(tokens))
            self.df.update(set(tokens))
        self.avg_len = (sum(lengths) / len(lengths)) if lengths else 1.0
        n = max(1, len(self.chunks))
        self.idf = {term: math.log((n + 1) / (df + 1)) + 1 for term, df in self.df.items()}
        max_idf = math.log(n + 1) + 1
        for chunk in self.chunks:
            chunk["_len"] = len(chunk["_tokens"])
            chunk["_tf"] = Counter(chunk["_tokens"])
            self.vectors.append(self._embed_tokens(chunk["_tokens"], max_idf))
        self.stats = {
            "documents": len({c["doc_id"] for c in self.chunks}),
            "chunks": len(self.chunks),
            "avg_chars": round(sum(c["char_count"] for c in self.chunks) / len(self.chunks), 1) if self.chunks else 0,
            "max_chars": MAX_CHARS,
            "overlap": OVERLAP,
            "embedding": f"char-ngram-hash-{EMBED_DIM}d",
        }

    # ---------------- 向量 ----------------
    def _embed_tokens(self, tokens: list[str], max_idf: float) -> list[float]:
        vec = [0.0] * EMBED_DIM
        counts = Counter(tokens)
        for token, tf in counts.items():
            weight = (1 + math.log(tf)) * self.idf.get(token, max_idf)
            index, sign = hash_token(token, EMBED_DIM)
            vec[index] += sign * weight
        norm = math.sqrt(sum(v * v for v in vec))
        if norm:
            vec = [v / norm for v in vec]
        return vec

    def embed_query(self, query: str) -> list[float]:
        max_idf = math.log(max(1, len(self.chunks)) + 1) + 1
        return self._embed_tokens(tokenize(query), max_idf)

    # ---------------- BM25 ----------------
    def _bm25(self, query_tokens: list[str], chunk: dict) -> float:
        k1, b = 1.5, 0.75
        score = 0.0
        for token in query_tokens:
            tf = chunk["_tf"].get(token, 0)
            if not tf:
                continue
            idf = self.idf.get(token, 0.0)
            denom = tf + k1 * (1 - b + b * chunk["_len"] / self.avg_len)
            score += idf * (tf * (k1 + 1)) / denom
        return score

    def search(self, query: str, k: int = 4, min_score: float = 0.12) -> list[dict]:
        query = (query or "").strip()
        if not query or not self.chunks:
            return []
        q_tokens = tokenize(query)
        if not q_tokens:
            return []
        q_unique = set(q_tokens)
        generic = {"歌单", "音乐", "推荐", "怎么", "如何", "什么", "哪些", "应该", "可以", "需要", "能量", "区间", "歌曲", "适合"}
        focus = [t for t in q_unique if len(t) >= 2 and t not in generic][:5]
        q_vec = self.embed_query(query)

        raw = []
        for idx, chunk in enumerate(self.chunks):
            lexical = self._bm25(q_tokens, chunk)
            vector = cosine(q_vec, self.vectors[idx])
            raw.append((idx, lexical, vector))
        max_lex = max(x[1] for x in raw) or 1.0
        results: list[dict] = []
        for idx, lexical, vector in raw:
            chunk = self.chunks[idx]
            lex_norm = lexical / max_lex if max_lex else 0.0
            coverage = len(q_unique & set(chunk["_tokens"])) / max(1, len(q_unique))
            # 用 query 覆盖率抑制“只碰巧命中一个常见二元组”的虚高分
            score = 0.45 * lex_norm * coverage + 0.55 * max(0.0, vector)
            # 说明“知识库边界/引用规则”的元文档，不应压过具体场景资料；
            # 只有当问题本身在问曲库、引用、隐私等边界时才保留权重。
            if chunk["doc_id"] == "kb-catalog-citations" and not re.search(r"曲库|引用|来源|边界|隐私|版权|歌词|下载|事实|知识库|资料", query):
                score *= 0.55
            section_text = chunk["section"] + " " + chunk["doc_title"]
            focus_hits = sum(1 for term in focus if term in section_text)
            score += min(2, focus_hits) * 0.07
            if score <= 0:
                continue
            # 精确短语命中是中文检索的强信号，作为小幅加成
            compact_query = re.sub(r"\s+", "", query)
            compact_text = re.sub(r"\s+", "", chunk["text"])
            if len(compact_query) >= 4 and compact_query in compact_text:
                score += 0.08
            results.append({
                "chunk_id": chunk["chunk_id"],
                "doc_id": chunk["doc_id"],
                "doc_title": chunk["doc_title"],
                "section": chunk["section"],
                "text": chunk["text"],
                "source": chunk["source"],
                "license": chunk["license"],
                "updated": chunk["updated"],
                "path": chunk["path"],
                "char_count": chunk["char_count"],
                "score": round(min(1.0, score), 4),
                "lexical": round(lex_norm, 4),
                "coverage": round(coverage, 4),
                "vector": round(vector, 4),
            })
        results.sort(key=lambda x: (-x["score"], x["chunk_id"]))
        if not results or results[0]["score"] < min_score:
            return []
        if results[0]["coverage"] < 0.18:
            return []
        results = [r for r in results if r["score"] >= min_score]
        return results[:max(1, min(k, 8))]

    # ---------------- 上下文 ----------------
    @staticmethod
    def format_context(hits: list[dict]) -> str:
        blocks = []
        for i, hit in enumerate(hits, 1):
            blocks.append(
                f"[K{i}] 来源：{hit['doc_title']} / {hit['section']}（{hit['source']}，{hit['path']}）\n"
                f"{hit['text']}"
            )
        return "\n\n".join(blocks)

    @staticmethod
    def citations(hits: list[dict]) -> list[dict]:
        return [
            {
                "id": f"K{i}",
                "chunk_id": h["chunk_id"],
                "title": h["doc_title"],
                "section": h["section"],
                "source": h["source"],
                "path": h["path"],
                "score": h["score"],
                "snippet": truncate(h["text"], 100),
            }
            for i, h in enumerate(hits, 1)
        ]

    def sample_chunks(self, n: int = 3) -> list[dict]:
        if not self.chunks:
            return []
        picks = [0, len(self.chunks) // 2, len(self.chunks) - 1][:n]
        return [
            {k: v for k, v in self.chunks[i].items() if not k.startswith("_")}
            for i in picks
        ]
