#!/usr/bin/env python3
"""实验6报告用 Harness 架构图与 Agent 循环图（Pillow）。"""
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
RED = "#b03a48"
BG = "#ffffff"
PANEL = "#f4f7fc"
LINE = "#c9d5e8"


def font(size, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)


def lines(text):
    return (text,) if isinstance(text, str) else tuple(text)


def center(d, box, text, f, fill=INK, spacing=6):
    x0, y0, x1, y1 = box
    ls = lines(text)
    hs = [d.textbbox((0, 0), s, font=f)[3] for s in ls]
    total = sum(hs) + spacing * (len(ls) - 1)
    y = y0 + (y1 - y0 - total) / 2
    for s, h in zip(ls, hs):
        w = d.textbbox((0, 0), s, font=f)[2]
        d.text((x0 + (x1 - x0 - w) / 2, y), s, font=f, fill=fill)
        y += h + spacing


def box(d, xy, text, f, fill="#eef4fb", outline=BLUE, radius=14, width=2, text_fill=INK):
    d.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)
    center(d, xy, text, f, text_fill)


def arrow(d, start, end, color=MUTED, width=3, dashed=False):
    x0, y0 = start
    x1, y1 = end
    if dashed:
        dist = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(dist // 12))
        for i in range(0, n, 2):
            a, b = i / n, min(1, (i + 1) / n)
            d.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a),
                    (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)], fill=color, width=width)
    else:
        d.line([start, end], fill=color, width=width)
    angle = math.atan2(y1 - y0, x1 - x0)
    size = 13
    p1 = (x1 - size * math.cos(angle - 0.42), y1 - size * math.sin(angle - 0.42))
    p2 = (x1 - size * math.cos(angle + 0.42), y1 - size * math.sin(angle + 0.42))
    d.polygon([end, p1, p2], fill=color)


def title(d, text, sub):
    d.text((55, 32), text, font=font(36, True), fill=INK)
    d.text((57, 84), sub, font=font(19), fill=MUTED)


def make_harness():
    W, H = 1600, 920
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    title(d, "实验6 · Harness 运行时结构", "任务、上下文、模型、工具、检查与日志都由外围程序组织")

    # 输入
    box(d, (40, 150, 260, 330), ("任务输入", "目标 / 成功标准", "max_steps", "total_timeout", "confirm 策略"),
        font(18), fill="#eef4fb")
    # Harness 大框
    d.rounded_rectangle((310, 125, 1210, 710), radius=18, fill="#f8fbff", outline=BLUE, width=3)
    d.text((335, 138), "AgentHarness（echomind/harness.py）", font=font(20, True), fill=BLUE)

    inner = [
        ("上下文组织", "system + goal\n+ 工具结果\n+ 错误反馈", 335, 185, 555, 300),
        ("模型调用", "CloudLLM\n原生 tools\n/ JSON 动作", 575, 185, 795, 300),
        ("动作与参数校验", "allowlist\nJSON Schema\n范围/枚举", 815, 185, 1035, 300),
        ("确认门", "写工具\n预览影响\n同意/拒绝/超时", 815, 335, 1035, 450),
        ("工具分发与执行", "search_songs\nplaylist_stats\nsave_playlist", 575, 335, 795, 450),
        ("结果检查", "song_ids 来源\n统计是否完成\n每歌手≤2", 335, 335, 555, 450),
        ("停止与限额", "max_steps / max_tool_calls\ntotal_timeout\ncancel 检查点", 335, 500, 555, 610),
        ("运行日志", "agent_runs.jsonl\nruns/<id>.json\n脱敏", 575, 500, 795, 610),
        ("确认记录", "approved /\nrejected /\ntimeout", 815, 500, 1035, 610),
    ]
    for text, sub, x0, y0, x1, y1 in inner:
        box(d, (x0, y0, x1, y1), (text, sub), font(16, True), fill="#e8f2ff", outline=BLUE, width=2)
        # 子文字用普通字号重绘，避免标题和内容同字号
        d.rectangle((x0 + 1, y0 + 1, x1 - 1, y1 - 1), fill="#e8f2ff")
        center(d, (x0, y0, x1, y0 + 45), text, font(17, True))
        center(d, (x0, y0 + 47, x1, y1), sub, font(13), fill=INK, spacing=3)

    # 右侧
    box(d, (1270, 150, 1550, 300), ("模型（外部依赖）", "gpt-oss-20b", "OpenAI 兼容", "tool_calls + usage"), font(17),
        fill="#fff3e6", outline=ORANGE)
    box(d, (1270, 370, 1550, 620), ("工具（本软件）", "search_songs", "playlist_stats", "save_playlist", "submit_result"),
        font(16), fill="#eaf7f7", outline=TEAL)
    box(d, (1270, 690, 1550, 790), ("数据文件", "songs.json", "saved_playlists.json"), font(15),
        fill="#eaf7f7", outline=TEAL)

    arrow(d, (260, 240), (310, 240))
    arrow(d, (1210, 240), (1270, 240), color=ORANGE)
    arrow(d, (1270, 300), (1210, 390), color=ORANGE, dashed=True)
    arrow(d, (1210, 470), (1270, 470), color=TEAL)
    arrow(d, (1270, 560), (1210, 560), color=TEAL, dashed=True)
    arrow(d, (1270, 720), (1210, 580), color=TEAL, dashed=True)
    d.text((1222, 215), "tool_calls", font=font(13), fill=ORANGE)
    d.text((1218, 445), "调用", font=font(13), fill=TEAL)
    d.text((1222, 530), "结果", font=font(13), fill=TEAL)

    # 控制说明
    d.rounded_rectangle((55, 760, 1210, 835), radius=10, fill=PANEL, outline=LINE)
    d.text((75, 772), "关键点：程序执行限制，不靠提示词；模型只能提出动作，不能直接执行函数；写操作先确认；结果由程序检查后才判定完成。",
           font=font(16), fill=INK)
    # 流程箭头
    arrow(d, (555, 240), (575, 240))
    arrow(d, (795, 240), (815, 240))
    arrow(d, (925, 300), (925, 335))
    arrow(d, (815, 392), (795, 392), color=TEAL)
    arrow(d, (575, 392), (555, 392), color=TEAL)
    arrow(d, (445, 450), (445, 500))
    arrow(d, (795, 450), (795, 500))
    img.save(OUT / "harness-architecture.png")
    print("wrote", OUT / "harness-architecture.png")


def make_loop():
    W, H = 1600, 680
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    title(d, "实验6 · 单 Agent 循环与停止检查", "模型提出调用 → 程序校验/执行 → 结果回填 → 模型继续或提交结果")

    boxes = [
        ("接收目标", "目标 + 成功标准", 40, 230, 210, 350, "#eef4fb", BLUE),
        ("模型决策", "tool_calls 或\nsubmit_result", 250, 230, 450, 350, "#e8f2ff", BLUE),
        ("程序校验", "白名单 / Schema\n权限 / 范围", 500, 230, 700, 350, "#e8f2ff", BLUE),
        ("确认门", "仅写工具\n同意 / 拒绝 / 超时", 750, 230, 960, 350, "#fff3e6", ORANGE),
        ("工具执行", "只读或写入\n超时/异常", 1010, 230, 1210, 350, "#eaf7f7", TEAL),
        ("结果回填", "tool 消息\n+ 调用记录", 1260, 230, 1460, 350, "#eaf7f7", TEAL),
        ("最终检查", "song_ids 来源\n统计 / 保存\n每歌手≤2", 1260, 470, 1460, 590, "#e8f2ff", BLUE),
        ("完成 / 失败", "明确 status\n和 reason", 1010, 470, 1210, 590, "#eef4fb", BLUE),
    ]
    for text, sub, x0, y0, x1, y1, fill, outline in boxes:
        d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=fill, outline=outline, width=2)
        center(d, (x0, y0, x1, y0 + 38), text, font(17, True))
        center(d, (x0, y0 + 40, x1, y1), sub, font(13), fill=INK, spacing=3)

    coords = [(210, 290), (250, 290), (450, 290), (500, 290), (700, 290), (750, 290),
              (960, 290), (1010, 290), (1210, 290), (1260, 290)]
    for i in range(0, len(coords), 2):
        arrow(d, coords[i], coords[i + 1])

    # 回填后回到模型
    arrow(d, (1360, 350), (1360, 410), color=BLUE)
    arrow(d, (1360, 410), (350, 410), color=BLUE)
    arrow(d, (350, 410), (350, 350), color=BLUE)
    d.text((720, 385), "未完成：把工具结果/错误加入上下文，进入下一轮", font=font(14), fill=BLUE)

    # 提交后到检查
    arrow(d, (1360, 230), (1360, 180), color=BLUE)
    arrow(d, (1360, 180), (1360, 470), color=BLUE, dashed=True)
    d.text((1372, 440), "submit_result", font=font(13), fill=BLUE)

    # 检查到完成/失败
    arrow(d, (1260, 530), (1210, 530))
    # 限制框
    d.rounded_rectangle((40, 450, 930, 610), radius=12, fill="#fff8f8", outline=RED, width=2)
    d.text((62, 468), "程序在每个检查点执行停止/限额（不是提示词约束）：", font=font(16, True), fill=RED)
    d.text((62, 505), "· max_steps：一步 = 一次模型决策；达到上限 → status=step_limit",
           font=font(14), fill=INK)
    d.text((62, 538), "· max_tool_calls / total_timeout / cancel()：达到后停止等待 → tool_limit / timeout / cancelled",
           font=font(14), fill=INK)
    d.text((62, 571), "· 模型或工具失败：把错误回传，有限次修正；超过上限 → failed",
           font=font(14), fill=INK)
    img.save(OUT / "agent-loop.png")
    print("wrote", OUT / "agent-loop.png")


if __name__ == "__main__":
    make_harness()
    make_loop()
