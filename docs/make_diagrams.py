#!/usr/bin/env python3
"""生成报告用架构图、RAG 流程图与对比图（Pillow，无第三方绘图库）。"""
from __future__ import annotations

import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "assets"
OUT.mkdir(parents=True, exist_ok=True)

FONT_REG = "C:/Windows/Fonts/msyh.ttc"
FONT_BOLD = "C:/Windows/Fonts/msyhbd.ttc"
INK = "#1f2a44"
MUTED = "#5f6f8f"
BLUE = "#2f5fb3"
TEAL = "#0f8b8d"
ORANGE = "#c76b1a"
BG = "#ffffff"
PANEL = "#f4f7fc"
LINE = "#c9d5e8"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)


def _as_lines(text):
    if isinstance(text, str):
        return (text,)
    return tuple(text)


def center_text(draw, box, text, f, fill=INK, spacing=6):
    x0, y0, x1, y1 = box
    lines = _as_lines(text)
    heights = [draw.textbbox((0, 0), line, font=f)[3] for line in lines]
    total = sum(heights) + spacing * (len(lines) - 1)
    y = y0 + (y1 - y0 - total) / 2
    for line, h in zip(lines, heights):
        w = draw.textbbox((0, 0), line, font=f)[2]
        draw.text((x0 + (x1 - x0 - w) / 2, y), line, font=f, fill=fill)
        y += h + spacing


def box(draw, xy, text, f, fill="#eef4fb", outline=BLUE, radius=16, width=2, text_fill=INK):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)
    center_text(draw, xy, text, f, fill=text_fill)


def arrow(draw, start, end, color=MUTED, width=3, dashed=False):
    x0, y0 = start
    x1, y1 = end
    if dashed:
        dist = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(dist // 12))
        for i in range(0, n, 2):
            a = i / n
            b = min(1, (i + 1) / n)
            draw.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a),
                       (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)], fill=color, width=width)
    else:
        draw.line([start, end], fill=color, width=width)
    angle = math.atan2(y1 - y0, x1 - x0)
    size = 14
    p1 = (x1 - size * math.cos(angle - 0.42), y1 - size * math.sin(angle - 0.42))
    p2 = (x1 - size * math.cos(angle + 0.42), y1 - size * math.sin(angle + 0.42))
    draw.polygon([end, p1, p2], fill=color)


def title(draw, text, sub=""):
    draw.text((60, 38), text, font=font(38, True), fill=INK)
    if sub:
        draw.text((62, 92), sub, font=font(20), fill=MUTED)


def legend(draw):
    x, y = 60, 846
    draw.rounded_rectangle((x, y, x + 22, y + 22), radius=5, fill="#eef4fb", outline=BLUE, width=2)
    draw.text((x + 32, y - 4), "本软件模块", font=font(19), fill=MUTED)
    x += 190
    draw.rounded_rectangle((x, y, x + 22, y + 22), radius=5, fill="#fff3e6", outline=ORANGE, width=2)
    draw.text((x + 32, y - 4), "外部依赖", font=font(19), fill=MUTED)
    x += 160
    draw.rounded_rectangle((x, y, x + 22, y + 22), radius=5, fill="#eaf7f7", outline=TEAL, width=2)
    draw.text((x + 32, y - 4), "本地数据 / 知识库", font=font(19), fill=MUTED)


def make_architecture():
    W, H = 1600, 900
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    title(d, "EchoMind 2.0 总体架构", "分层职责、工具调用与外部依赖")

    box(d, (60, 180, 250, 300), ("用户", "自然语言 / 筛选"), font(22, True))
    box(d, (330, 160, 650, 320), ("Web 前端", "输入区 · 歌单 · 知识问答 · 轨迹", "（index.html / css / js）"), font(21))
    box(d, (730, 180, 950, 300), ("HTTP 接口层", "app.py", "校验 / 路由 / 错误码"), font(20))
    box(d, (1040, 150, 1540, 340), ("Agent 编排（echomind/agent.py）", "① 规划：LLM 输出画像 JSON",
                                    "② 检索知识库  ③ 召回曲库", "④ 多样性重排  ⑤ 文案 / 引用校验"),
        font(19), fill="#e8f2ff", width=3)

    box(d, (760, 450, 1110, 560), ("本地工具层", "search_knowledge · search_songs", "build_playlist · output_validator"), font(18))
    box(d, (1190, 450, 1520, 570), ("云端 LLM", "OpenAI 兼容接口", "gpt-oss-20b", "（超时 / 限流 / 坏 JSON 降级）"),
        font(18), fill="#fff3e6", outline=ORANGE)

    box(d, (60, 680, 300, 800), ("本地文件", "songs.json", "knowledge/*.md", "logs/*.jsonl"), font(18),
        fill="#eaf7f7", outline=TEAL)
    box(d, (400, 680, 700, 800), ("曲库", "24 首虚构歌曲", "字段校验 / 候选打分"), font(18),
        fill="#eaf7f7", outline=TEAL)
    box(d, (820, 680, 1120, 800), ("知识库", "5 篇 Markdown / 28 片段", "BM25 + 哈希向量 / Top-k"), font(18),
        fill="#eaf7f7", outline=TEAL)

    arrow(d, (250, 240), (330, 240))
    arrow(d, (650, 240), (730, 240))
    arrow(d, (950, 240), (1040, 240))
    d.text((672, 200), "HTTP", font=font(16), fill=MUTED)
    d.text((960, 205), "函数调用", font=font(16), fill=MUTED)

    arrow(d, (1180, 340), (1010, 450), color=BLUE)
    d.text((1000, 385), "工具调用", font=font(16), fill=BLUE)
    arrow(d, (1270, 340), (1360, 450), color=ORANGE)
    d.text((1300, 385), "Prompt / JSON", font=font(16), fill=ORANGE)
    arrow(d, (1460, 450), (1410, 340), color=ORANGE, dashed=True)
    d.text((1468, 385), "返回", font=font(15), fill=ORANGE)

    arrow(d, (900, 560), (900, 680), color=BLUE)
    d.text((915, 610), "Top-k 片段", font=font(16), fill=BLUE)
    arrow(d, (820, 560), (620, 680), color=BLUE)
    d.text((650, 610), "候选歌曲", font=font(16), fill=BLUE)
    arrow(d, (300, 740), (400, 740), color=TEAL)
    d.text((306, 705), "只读加载", font=font(15), fill=TEAL)
    arrow(d, (700, 740), (820, 740), color=TEAL, dashed=True)
    d.text((705, 705), "初始化", font=font(15), fill=TEAL)

    d.rounded_rectangle((60, 820, 1540, 870), radius=10, fill=PANEL, outline=LINE)
    d.text((82, 832), "关键边界：模型只负责“理解需求 / 组织解释”，不直接选歌；歌曲由本地工具选择，受数量、歌手、匹配度约束。",
           font=font(17), fill=INK)
    img.save(OUT / "architecture.png")
    print("wrote", OUT / "architecture.png")


def make_rag_flow():
    W, H = 1600, 620
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    title(d, "RAG 最小链路与失败降级", "检索 → 上下文 → 生成 → 引用校验")

    y = 250
    specs = [
        (("问题输入", "/ask"), 40, 180),
        (("查询构造", "+ 分词"), 250, 190),
        (("混合检索", "BM25 + 向量"), 470, 230),
        (("Top-k", "阈值 0.12"), 730, 190),
        (("上下文", "[K1]…[K4]"), 950, 210),
        (("Prompt v2", "JSON 约束"), 1190, 200),
        (("云端 LLM", "/ 抽取式降级"), 1410, 180),
    ]
    centers = []
    for text, x, w in specs:
        box(d, (x, y, x + w, y + 120), text, font(18, True))
        centers.append(x + w / 2)
    for i in range(len(centers) - 1):
        arrow(d, (centers[i] + specs[i][2] / 2, y + 60), (centers[i + 1] - specs[i + 1][2] / 2, y + 60))

    box(d, (1180, 470, 1510, 555), ("引用校验", "编号必须在本次 Top-k"), font(18), fill="#e8f2ff")
    arrow(d, (1500, 370), (1440, 470), color=BLUE)
    box(d, (850, 470, 1120, 555), ("回答 + 出处", "或“资料不足”"), font(18), fill="#e8f2ff")
    arrow(d, (1230, 512), (1120, 512))
    box(d, (500, 470, 790, 555), ("无片段 / 引用越界", "→ 不编造，降级"), font(17), fill="#fff3e6", outline=ORANGE)
    arrow(d, (650, 370), (650, 470), color=ORANGE, dashed=True)

    d.text((40, 390), "资料不足时直接拒答；\n引用编号越界时降级为抽取式回答。", font=font(17), fill=MUTED)
    d.text((40, 455), "k=4；上下文每段带标题、来源与许可；\n历史只保留最近 4 条。", font=font(16), fill=MUTED)
    d.rounded_rectangle((40, 560, 1560, 600), radius=10, fill=PANEL, outline=LINE)
    d.text((60, 568), "评分：0.45 × BM25 覆盖率 + 0.55 × cosine；Top-1 分数 < 0.12 或 query 覆盖率 < 0.18 时判为“资料不足”。",
           font=font(16), fill=INK)
    img.save(OUT / "rag-flow.png")
    print("wrote", OUT / "rag-flow.png")


def make_latency_chart():
    path = ROOT / "lab5" / "outputs" / "comparison.json"
    if not path.exists():
        print("skip latency chart: no comparison.json")
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data:
        return
    W, H = 1400, 620
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    title(d, "直接模型组与 RAG 组耗时（毫秒）", "同一模型、同一问题、独立上下文")
    labels = [x["question"]["id"] for x in data]
    direct = [x["direct"].get("latency_ms", 0) for x in data]
    rag = [x["rag"].get("latency_ms", 0) for x in data]
    left, top, right, bottom = 140, 180, 1320, 500
    maxv = max(direct + rag + [1])
    for i in range(5):
        y = bottom - (bottom - top) * i / 4
        d.line((left, y, right, y), fill="#e6edf7", width=1)
        d.text((70, y - 12), f"{int(maxv * i / 4)}", font=font(16), fill=MUTED)
    group = (right - left) / len(labels)
    barw = group * 0.26
    for i, lab in enumerate(labels):
        x = left + group * i + group * 0.18
        for j, val in enumerate([direct[i], rag[i]]):
            h = (bottom - top) * val / maxv
            color = "#7aa7e8" if j == 0 else "#0f8b8d"
            d.rounded_rectangle((x + j * (barw + 8), bottom - h, x + j * (barw + 8) + barw, bottom), radius=4, fill=color)
            d.text((x + j * (barw + 8), bottom - h - 26), str(int(val)), font=font(15), fill=INK)
        d.text((x + barw / 2, bottom + 18), lab, font=font(17), fill=INK)
    d.rectangle((980, 100, 1000, 120), fill="#7aa7e8")
    d.text((1010, 96), "直接模型", font=font(17), fill=MUTED)
    d.rectangle((1140, 100, 1160, 120), fill="#0f8b8d")
    d.text((1170, 96), "RAG", font=font(17), fill=MUTED)
    d.text((140, 550), "注：时间为单次调用实测值，受公共接口排队影响；RAG 组含检索与引用校验时间。",
           font=font(16), fill=MUTED)
    img.save(OUT / "latency.png")
    print("wrote", OUT / "latency.png")


if __name__ == "__main__":
    make_architecture()
    make_rag_flow()
    make_latency_chart()
