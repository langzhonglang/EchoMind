#!/usr/bin/env python3
"""实验2报告用图：用例图与核心用户流程。"""
from __future__ import annotations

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


def font(size, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)


def lines(text):
    return (text,) if isinstance(text, str) else tuple(text)


def center(d, box, text, f, fill=INK, spacing=5):
    x0, y0, x1, y1 = box
    ls = lines(text)
    hs = [d.textbbox((0, 0), s, font=f)[3] for s in ls]
    total = sum(hs) + spacing * (len(ls) - 1)
    y = y0 + (y1 - y0 - total) / 2
    for s, h in zip(ls, hs):
        w = d.textbbox((0, 0), s, font=f)[2]
        d.text((x0 + (x1 - x0 - w) / 2, y), s, font=f, fill=fill)
        y += h + spacing


def arrow(d, start, end, color=MUTED, width=2, dashed=False):
    x0, y0 = start
    x1, y1 = end
    if dashed:
        dist = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(dist // 10))
        for i in range(0, n, 2):
            a, b = i / n, min(1, (i + 1) / n)
            d.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a),
                    (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)], fill=color, width=width)
    else:
        d.line([start, end], fill=color, width=width)
    angle = math.atan2(y1 - y0, x1 - x0)
    size = 10
    p1 = (x1 - size * math.cos(angle - 0.45), y1 - size * math.sin(angle - 0.45))
    p2 = (x1 - size * math.cos(angle + 0.45), y1 - size * math.sin(angle + 0.45))
    d.polygon([end, p1, p2], fill=color)


def actor(d, x, y, label):
    d.ellipse((x - 18, y - 80, x + 18, y - 44), fill="#eef4fb", outline=BLUE, width=2)
    d.line((x, y - 44, x, y + 10), fill=BLUE, width=2)
    d.line((x - 35, y - 20, x + 35, y - 20), fill=BLUE, width=2)
    d.line((x, y + 10, x - 28, y + 50), fill=BLUE, width=2)
    d.line((x, y + 10, x + 28, y + 50), fill=BLUE, width=2)
    center(d, (x - 100, y + 58, x + 100, y + 120), label, font(21, True))


def ellipse(d, xy, text, fill="#eef4fb", outline=BLUE):
    d.ellipse(xy, fill=fill, outline=outline, width=2)
    center(d, xy, text, font(22, True))


def make_usecase():
    W, H = 1600, 900
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((50, 28), "EchoMind 用例图（需求 V1）", font=font(38, True), fill=INK)
    d.text((52, 78), "主要用户听完歌；内容维护者维护曲库与知识库；保存歌单必须确认", font=font(22), fill=MUTED)

    d.rounded_rectangle((430, 130, 1180, 790), radius=20, fill="#f8fbff", outline=BLUE, width=3)
    d.text((455, 145), "EchoMind 系统边界", font=font(23, True), fill=BLUE)
    actor(d, 180, 420, ("听歌者", "主要用户"))
    actor(d, 1430, 420, ("内容维护者", "次要用户"))

    cases = {
        "input": ((560, 210, 810, 300), "输入听歌需求"),
        "generate": ((560, 335, 810, 425), "生成个性化歌单"),
        "reason": ((560, 460, 810, 550), "查看推荐理由"),
        "play": ((560, 585, 810, 675), "播放/导出歌单"),
        "feedback": ((560, 705, 810, 790), "反馈调整"),
        "save": ((900, 335, 1140, 425), "保存歌单"),
        "maintain": ((900, 585, 1140, 675), "维护曲库/知识库"),
    }
    for key, (box, text) in cases.items():
        fill = "#fff3e6" if key == "save" else "#e8f2ff"
        outline = ORANGE if key == "save" else BLUE
        ellipse(d, box, text, fill=fill, outline=outline)
    # 主要用户连线
    for key in ("input", "generate", "reason", "play", "feedback"):
        box = cases[key][0]
        arrow(d, (215, 420), (box[0], (box[1] + box[3]) / 2), color=BLUE)
    # 次要用户
    arrow(d, (1395, 420), (cases["maintain"][0][2], 630), color=TEAL)
    # include / extend
    arrow(d, (685, 335), (685, 300), color=MUTED, dashed=True)
    d.text((700, 305), "include", font=font(16), fill=MUTED)
    arrow(d, (810, 380), (900, 380), color=ORANGE, dashed=True)
    d.text((820, 390), "确认后写入", font=font(16), fill=ORANGE)
    # 反馈回到生成
    arrow(d, (810, 745), (850, 745), color=BLUE)
    d.line((850, 745, 850, 380), fill=BLUE, width=2)
    arrow(d, (850, 380), (810, 380), color=BLUE)
    d.text((860, 700), "调整后重生成", font=font(16), fill=BLUE)

    # note
    d.rounded_rectangle((50, 820, 1550, 865), radius=8, fill=PANEL, outline=LINE)
    d.text((70, 831), "实线：参与者使用；虚线：include/扩展或确认后写入；保存歌单为写操作，拒绝/超时均不执行。",
           font=font(18), fill=INK)
    img.save(OUT / "lab2-usecase.png")
    print("wrote", OUT / "lab2-usecase.png")


def make_flow():
    W, H = 1600, 620
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((50, 28), "核心用户流程（MVP）", font=font(38, True), fill=INK)
    d.text((52, 78), "一条主流程 + 三个失败分支；不追求一次覆盖所有音乐需求", font=font(22), fill=MUTED)

    boxes = [
        ("① 输入", "描述 / 标签\n能量 / 长度", 40, 230, 230, 360, "#eef4fb", BLUE),
        ("② 结构化", "情绪 / 场景\n风格 / 语种", 280, 230, 470, 360, "#eef4fb", BLUE),
        ("③ 召回打分", "曲库候选\n可解释分数", 520, 230, 710, 360, "#e8f2ff", BLUE),
        ("④ 重排", "每歌手≤2\n数量 4–12", 760, 230, 950, 360, "#e8f2ff", BLUE),
        ("⑤ 生成结果", "标题 / 列表\n理由 / 引用", 1000, 230, 1190, 360, "#eaf7f7", TEAL),
        ("⑥ 使用", "播放 / 导出\n换一批", 1240, 230, 1510, 360, "#eaf7f7", TEAL),
    ]
    for text, sub, x0, y0, x1, y1, fill, outline in boxes:
        d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=fill, outline=outline, width=2)
        center(d, (x0, y0, x1, y0 + 42), text, font(21, True))
        center(d, (x0, y0 + 44, x1, y1), sub, font(17), fill=INK, spacing=3)
    for i in range(len(boxes) - 1):
        arrow(d, (boxes[i][4], 295), (boxes[i + 1][2], 295), color=BLUE)

    # 失败分支
    d.rounded_rectangle((280, 440, 470, 540), radius=12, fill="#fff8f8", outline="#b03a48", width=2)
    center(d, (280, 440, 470, 540), ("信息不足", "追问 2–3 个选项"), font(18), fill=INK)
    arrow(d, (375, 360), (375, 440), color="#b03a48", dashed=True)

    d.rounded_rectangle((760, 440, 950, 540), radius=12, fill="#fff8f8", outline="#b03a48", width=2)
    center(d, (760, 440, 950, 540), ("无结果/超时", "可读错误 + 重试"), font(18), fill=INK)
    arrow(d, (855, 360), (855, 440), color="#b03a48", dashed=True)

    d.rounded_rectangle((1000, 440, 1190, 540), radius=12, fill="#fff3e6", outline=ORANGE, width=2)
    center(d, (1000, 440, 1190, 540), ("保存", "预览影响 → 确认"), font(18), fill=INK)
    arrow(d, (1095, 360), (1095, 440), color=ORANGE, dashed=True)

    d.rounded_rectangle((40, 560, 1510, 600), radius=8, fill=PANEL, outline=LINE)
    d.text((60, 568), "MVP 只保证这一条：自然语言/标签 → 画像 → 候选 → 重排 → 歌单/理由 → 播放/导出；保存、历史、真实音频不在主流程。",
           font=font(18), fill=INK)
    img.save(OUT / "lab2-flow.png")
    print("wrote", OUT / "lab2-flow.png")


if __name__ == "__main__":
    make_usecase()
    make_flow()
