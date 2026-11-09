#!/usr/bin/env python3
"""生成实验6报告 DOCX（复用实验5的文档工具函数，保持同一格式）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lab5"))
sys.path.insert(0, str(ROOT))

from build_report import (
    setup_document, p, h1, h2, bullet, caption, code, table, figure,
    page_break, cover_info, GRAY, DARK_BLUE,
)
from docx.enum.text import WD_ALIGN_PARAGRAPH

OUT = ROOT / "lab6" / "outputs"
REPORT = ROOT.parent / "软工1班-24111302041-卫平政-实验6-工具调用、Agent与Harness实现.docx"


def load(name, default=None):
    path = OUT / name
    if not path.exists():
        return default if default is not None else {}
    return json.loads(path.read_text(encoding="utf-8"))


def short(text, limit=100):
    text = str(text or "").replace("\n", " ").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def trace_steps(run):
    rows = []
    for t in run.get("trace", []):
        event = t.get("event")
        if event == "model":
            rows.append((t.get("step"), "模型决策", ", ".join(t.get("tool_calls") or []) or "文本",
                         f"{t.get('duration_ms', 0)} ms", f"tokens={t.get('usage', {}).get('total_tokens', '—')}"))
        elif event == "tool":
            rows.append((t.get("step"), "工具 " + str(t.get("tool")), t.get("status"),
                         f"{t.get('duration_ms', 0)} ms", short(json.dumps(t.get("arguments"), ensure_ascii=False), 70)))
        elif event == "confirmation":
            rows.append((t.get("step"), "人工确认", t.get("status"), f"{t.get('duration_ms', 0)} ms", t.get("detail", "")))
        elif event == "final_check":
            rows.append((t.get("step"), "结果检查", t.get("status"), "—", t.get("detail", "")))
    return rows


def native_messages(run, limit=8):
    out = []
    for m in run.get("messages", []):
        role = m.get("role")
        if role == "system":
            out.append("[system]\n" + str(m.get("content", ""))[:1200])
        elif role == "user":
            content = str(m.get("content", ""))
            if content.startswith("TOOL_RESULT") or content.startswith("TOOL_ERROR"):
                out.append("[user / observation]\n" + content[:900])
            else:
                out.append("[user]\n" + content[:900])
        elif role == "assistant":
            block = "[assistant]\ncontent=" + json.dumps(m.get("content"), ensure_ascii=False)
            if m.get("tool_calls"):
                calls = []
                for c in m["tool_calls"]:
                    fn = c.get("function") or {}
                    raw_args = fn.get("arguments") or "{}"
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    except json.JSONDecodeError:
                        args = raw_args
                    calls.append({"id": c.get("id"), "name": fn.get("name"), "arguments": args})
                block += "\ntool_calls=" + json.dumps(calls, ensure_ascii=False, indent=2)
            out.append(block)
        elif role == "tool":
            out.append("[tool / result]\n" + str(m.get("content", ""))[:900])
        if len(out) >= limit:
            break
    return "\n\n".join(out)


def build(commit: str, tag: str, out_path: Path) -> None:
    normal = load("real_normal.json")
    ui = load("ui_harness.json")
    cases = load("case_summary.json")
    checks = load("tool_checks.json", [])
    log_lines = []
    log_path = ROOT / "docs" / "evidence" / "agent-runs.jsonl"
    if log_path.exists():
        log_lines = log_path.read_text(encoding="utf-8").splitlines()

    doc = setup_document()
    # ---------------- 封面 ----------------
    for _ in range(3):
        p(doc, "", after=0)
    p(doc, "实验 6", size=26, bold=True, color=DARK_BLUE, align=WD_ALIGN_PARAGRAPH.CENTER, after=10)
    p(doc, "工具调用、Agent 与 Harness 实现", size=20, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, after=10)
    p(doc, "实 验 报 告", size=16, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, after=24)
    cover_info(doc, [
        ("项目名称：", "EchoMind 2.1 —— AI 个性化歌单生成器"),
        ("项目定位：", "实验6 的单 Agent Harness 版本（真实工具调用）"),
        ("技术栈：", "Python 3.12 标准库；OpenAI 兼容原生 tools；HTML/CSS/JS"),
        ("班级：", "软工1班"),
        ("学号：", "24111302041"),
        ("姓名：", "卫平政"),
        ("实验版本：", f"v2.0.0（实验5 基线） → {tag}（Harness）"),
        ("代码仓库：", f"本地 Git 仓库 ai-playlist，分支 main，Tag：v2.0.0 / {tag}"),
        ("报告日期：", "2026 年 11 月 9 日"),
    ])
    p(doc, "Commit：" + commit, size=9, color=GRAY, align=WD_ALIGN_PARAGRAPH.CENTER, before=8)
    page_break(doc)

    # ---------------- 1 ----------------
    h1(doc, "1. 实验目的")
    bullet(doc, "掌握工具接口定义、参数验证、权限边界和结果反馈：把曲库检索、统计、保存和结果提交封装成有 Schema 的工具，模型只能提出调用请求，不能执行任意函数或命令。")
    bullet(doc, "实现一个由模型根据目标和工具结果决定下一步操作、运行状态可查看且能够终止的单 Agent；所有循环、步数、工具次数、超时和重试限制都由程序执行。")
    bullet(doc, "编写运行时 Harness，完成上下文组织、工具执行、人工确认、结果检查、停止控制和日志记录，并用正常流程与 5 类边界情况验证其行为。")

    # ---------------- 2 ----------------
    h1(doc, "2. 实验内容")
    p(doc, "本实验在实验5 的 EchoMind 2.0 上增加一个独立的“工具型单 Agent”入口。实验5 的主流程是“规划 → RAG → 歌单构建”，模型只做规划和解释；实验6 的 Harness 让模型在循环中主动选择工具，由程序校验和执行，并在最终回答前检查结果。")
    caption(doc, "表 2-1　实验内容要求与本报告对应关系")
    table(doc,
          ["小节", "要求要点", "对应记录"],
          [
              ["2.1 任务选择与边界", "小范围、结果可检查；目标/数据/工具/停止/成功标准；程序预设 vs 模型决定；允许/确认/禁止", "3.1 节\n表 3-1 ~ 3-3"],
              ["2.2 工具接口与约束", "≥2 个可运行工具；名称/输入/类型/必填/返回/错误；允许列表、参数与访问检查；超时、写操作、幂等；正确/错误参数直测", "3.2 节\n表 3-4 ~ 3-5"],
              ["2.3 Agent 循环与状态", "循环图；真实模型与工具循环；调用/结果加入上下文；步数/超时/重试；成功标准由程序检查", "3.3 节\n图 3-1、表 3-6 ~ 3-7"],
              ["2.4 Harness 设计", "输入/上下文/执行/检查/日志的模块；模型调用、分发、校验、回传、停止；限制由程序执行；失败反馈", "3.4 节\n图 3-2、表 3-8 ~ 3-9"],
              ["2.5 失败处理与可观测性", "任务编号、时间、工具/参数、结果、错误、步数、耗时、状态；参数/异常/超时/步数上限；确认与超时；取消能力", "3.5 节\n表 3-10 ~ 3-11"],
              ["2.6 测试与结果分析", "≥5 类：正常、参数错误、工具异常、步数/时间限制、确认（同意/拒绝）；表格记录；是否用于个人软件与局限", "3.6 节\n表 3-12 ~ 3-14"],
          ],
          widths=[3.0, 9.2, 3.8], font_size=8.2)
    p(doc, "证据状态：本报告中的“已实测”指实际调用了云端模型或执行了工具/测试；“模拟触发”指用脚本化模型或注入异常来触发边界，并在表中明确标注；“代码可确认”指可从当前源码核对。正常流程使用真实云端模型和真实工具；异常与边界不冒充真实模型行为。", before=4)

    # ---------------- 3.1 ----------------
    h1(doc, "3. 操作记录")
    h2(doc, "3.1 任务选择与边界")
    p(doc, "任务选择“为深夜写代码生成 6 首歌单，并统计能量/BPM/歌手数”。选择它有三个原因：① 结果可检查——歌曲 id、数量、每歌手数量、平均能量都能从曲库和工具输出核对；② 需要多步工具协作——先检索候选，再做统计，再提交结果，能体现 Agent 循环；③ 与个人软件一致——EchoMind 已经有 24 首虚构曲库和统计口径，不需要引入新的外部数据或版权内容。")
    caption(doc, "表 3-1　任务卡")
    table(doc,
          ["项目", "内容"],
          [
              ["任务目标", "为「深夜写代码」生成 6 首歌单；统计 6 首的能量、BPM 范围、歌手数与每歌手上限"],
              ["可用数据", "data/songs.json 中 24 首虚构歌曲；每首含 id/歌名/歌手/风格/情绪/场景/能量/BPM/语种"],
              ["工具", "search_songs（检索）、playlist_stats（统计）、save_playlist（保存，需确认）、submit_result（提交结果）"],
              ["停止条件", "submit_result 通过检查；或达到 max_steps / max_tool_calls / total_timeout；或用户取消；或不可恢复错误"],
              ["成功标准", "至少一次 search_songs；至少一次 playlist_stats；final.song_ids 为 4–8 个、全部来自 search_songs 结果、不重复、每歌手≤2；不保存任务不得调用 save_playlist"],
              ["输入示例", "为「深夜写代码」生成 6 首歌单：先 search_songs，再 playlist_stats，最后在 final.song_ids 中给出 6 首。不要保存。"],
              ["预期结果", "3 步：search_songs → playlist_stats → submit_result；final 含 6 个合法 id 和统计摘要"],
          ],
          widths=[3.2, 12.9], font_size=8.2)

    caption(doc, "表 3-2　程序预设与模型决定的分工")
    table(doc,
          ["环节", "由谁决定", "说明"],
          [
              ["任务目标、成功标准、最大步数/时限", "程序预设", "调用方传入，Harness 不接受模型修改"],
              ["先检索还是先统计", "模型决定", "模型根据目标和工具结果选择下一步；程序只校验顺序是否满足成功标准"],
              ["工具名与参数", "模型提出", "必须来自工具白名单并通过 Schema"],
              ["是否执行工具", "程序决定", "参数不合法或未确认时不执行；模型不能绕过"],
              ["是否完成", "程序检查", "submit_result 只是候选结果，必须通过 _check_final 才把状态置为 completed"],
              ["是否重试/修正", "程序限制", "参数/工具错误回传给模型，最多 max_repairs 次；超过则失败"],
          ],
          widths=[3.4, 3.2, 9.5], font_size=8.1)
    p(doc, "允许自动执行、必须确认和明确禁止的操作如下。正常的检索与统计是只读的，可以自动执行；保存会写入 data/saved_playlists.json，必须先展示标题、歌曲数量和影响，再由用户明确同意；任意 shell、文件路径、网络请求、读取密钥或修改曲库都不在允许列表内。")
    caption(doc, "表 3-3　权限边界")
    table(doc,
          ["类别", "操作", "处理"],
          [
              ["允许自动执行", "search_songs、playlist_stats、submit_result", "只读或在内存中检查，不改变文件"],
              ["必须用户确认", "save_playlist", "展示 preview（标题、歌曲数、目标文件、同标题数量、overwrite），同意才执行；拒绝/超时都不执行"],
              ["明确禁止", "shell/任意函数、任意文件路径、访问密钥、修改 songs.json、未注册工具", "ToolRegistry 白名单直接拒绝；无动态执行入口"],
          ],
          widths=[3.2, 7.2, 5.7], font_size=8.2)
    p(doc, "正常任务的目标里明确写了“不要保存”，所以成功标准中的 require_save=False；保存是另一个任务，用来验证人工确认。这样不会把写操作混进正常演示，也能分别检查同意与拒绝。", before=4)

    # ---------------- 3.2 ----------------
    h2(doc, "3.2 工具接口与参数约束")
    p(doc, "工具集中在 echomind/tools.py，由 ToolRegistry 维护白名单。每个 ToolSpec 包含名称、用途、JSON Schema、处理函数、是否只读、是否需要确认、超时和影响的数据。工具执行前先做三层检查：名称必须在白名单；arguments 必须是对象；字段类型、必填、枚举、范围、数组长度和多余字段必须符合 Schema。")
    caption(doc, "表 3-4　工具接口")
    table(doc,
          ["工具", "用途", "必填参数", "返回", "错误 / 权限"],
          [
              ["search_songs", "按情绪/场景/风格/语种/能量区间检索曲库", "无（moods/scenes/genres/lang/energy_min/energy_max/limit 可选）",
               "count、total_matched、songs[]（id/歌名/歌手/风格/能量/BPM/语种）", "invalid_arguments、out_of_range、no_results；只读，5s"],
              ["playlist_stats", "对一组 id 统计数量、平均能量、BPM 范围、歌手/风格分布", "song_ids（1–12 个）",
               "count、avg_energy、bpm_min/max、artists、max_per_artist、artist_counts/genres", "unknown_song、invalid_arguments；只读，5s"],
              ["save_playlist", "把歌单写入 data/saved_playlists.json", "title、song_ids（4–12）；overwrite 可选",
               "playlist_id、created/existing、path、count", "conflict、unknown_song、storage_error；需确认，5s，幂等"],
              ["submit_result", "提交最终 answer 与 song_ids，结束任务", "answer、song_ids（4–8）",
               "accepted=true；最终检查由 Harness 执行", "参数校验；只读，1s"],
          ],
          widths=[2.7, 4.0, 3.6, 4.2, 3.6], font_size=7.5)

    p(doc, "以 search_songs 为例，Schema 的字段约束如下（完整定义在 ToolRegistry）：")
    code(doc, '''{
  "type": "object",
  "properties": {
    "moods": {"type": "array", "items": {"type": "string", "enum": [...]}, "maxItems": 6},
    "scenes": {"type": "array", "items": {"type": "string", "enum": [...]}, "maxItems": 6},
    "genres": {"type": "array", "items": {"type": "string", "enum": [...]}, "maxItems": 4},
    "lang": {"type": "string", "enum": ["any", "华语", "英语", "纯音乐"]},
    "energy_min": {"type": "integer", "minimum": 0, "maximum": 100},
    "energy_max": {"type": "integer", "minimum": 0, "maximum": 100},
    "limit": {"type": "integer", "minimum": 1, "maximum": 12}
  },
  "required": [],
  "additionalProperties": false
}''')
    p(doc, "执行前的白名单检查不允许模型生成任意函数名。ToolRegistry.call 首先 validate(name, args)，只有通过后才把处理函数提交到带超时的线程池；validate 失败不会进入执行层。下面的代码是核心检查：")
    code(doc, '''spec = self.specs.get(name)
if spec is None:
    raise ToolError("unknown_tool", f"工具 {name!r} 不在允许列表内")
if not isinstance(arguments, dict):
    raise ToolError("invalid_arguments", "arguments 必须是 JSON 对象")
# 逐字段检查 type/enum/minimum/maximum/minItems/maxItems/additionalProperties''')

    caption(doc, "表 3-5　接入 Agent 前的直接工具测试")
    rows = []
    for item in checks:
        result = item.get("result", {})
        if result.get("ok"):
            body = result.get("result", {})
            outcome = f"ok；" + (f"count={body.get('count')}" if "count" in body else "返回成功")
        else:
            outcome = f"{result.get('error', {}).get('code')}：{result.get('error', {}).get('message')}"
        rows.append([item.get("note", ""), item.get("tool", ""), short(json.dumps(item.get("args", {}), ensure_ascii=False), 58), short(outcome, 80)])
    table(doc, ["测试", "工具", "参数", "结果"], rows,
          widths=[4.4, 3.2, 4.7, 3.8], font_size=7.6)
    p(doc, "实测覆盖了正确参数与错误参数：正确 search 返回 6 首；limit=99 在执行前被拒绝；正确 stats 返回 2 首的统计；未知歌曲 s999 返回 unknown_song；os_system 不在白名单，返回 unknown_tool。模型接入后，同一套校验会被 Harness 再次调用，不能靠提示词跳过。", before=4)
    p(doc, "超时与写操作：每个工具由 ToolSpec.timeout 限制（默认 5s；submit 1s），ToolRegistry 用 ThreadPoolExecutor 等待；超时后返回 tool_timeout 且 cancelled=False，明确说明“停止等待不等于后台线程被强制终止”。save_playlist 使用临时文件 + os.replace 原子写入；相同 title+song_ids 的重复调用返回 existing，不重复追加；同标题但不同歌曲且 overwrite=false 返回 conflict，避免悄悄覆盖。")
    # ---------------- 3.3 ----------------
    h2(doc, "3.3 Agent 循环与状态")
    p(doc, "Agent 循环采用原生工具调用（OpenAI tools）而不是让模型输出一段不可检查的命令。CloudLLM 把 ToolRegistry.native_schemas() 作为 tools 发送给模型；模型返回 tool_calls，Harness 负责解析、校验、确认、执行，并把工具结果作为 role=tool 的消息加入后续上下文。模型只提出“下一步做什么”，执行权在程序。")
    caption(doc, "图 3-1　单 Agent 循环与停止检查")
    figure(doc, ROOT / "docs" / "assets" / "agent-loop.png", 16.2)
    p(doc, "循环的检查点：每次模型调用前检查 cancel、总时限和步数；每次工具执行前检查工具次数、参数和确认；工具返回后检查异常/超时；submit_result 后由 _check_final 检查成功标准。任何一项失败都返回明确的 status 和 reason，不能只凭模型说“完成”就结束。", before=4)

    p(doc, "下面是一次真实云端运行的消息片段。模型先调用 search_songs，得到 6 个候选；再调用 playlist_stats；最后调用 submit_result。工具结果确实被加入了 messages，而不是只打印到控制台。")
    code(doc, native_messages(normal, 8))

    caption(doc, "表 3-6　真实云端运行的状态")
    rows = trace_steps(normal)
    table(doc, ["step", "事件", "工具/动作", "耗时", "结果 / 备注"], rows,
          widths=[1.0, 2.6, 4.4, 2.0, 6.1], font_size=7.7)
    p(doc, f"该次运行 run_id={normal.get('run_id', '—')}，最终 status={normal.get('status')}，"
           f"steps={normal.get('steps')}，tool_calls={normal.get('tool_calls')}，总耗时 {normal.get('duration_ms', 0)/1000:.1f}s。"
           f"final.song_ids={normal.get('final', {}).get('song_ids')}；程序检查通过后才把状态置为 completed。", size=9, color=GRAY)

    caption(doc, "表 3-7　Harness 限制与一步的定义")
    table(doc,
          ["限制", "取值", "在哪里执行", "触发后的状态"],
          [
              ["max_steps", "6（本报告正常任务实际用 3 步）", "每次模型调用前；一步 = 一次模型决策", "step_limit"],
              ["max_tool_calls", "6", "每次工具执行前", "tool_limit"],
              ["total_timeout", "300s（CLI 参数；默认 240s）", "每次模型/工具调用前检查 monotonic 截止时间", "timeout"],
              ["LLM timeout", "75s（单次）", "CloudLLM.complete 的 urllib timeout", "model_error / 重试"],
              ["tool timeout", "5s（submit 1s）", "ToolRegistry 的 future.result(timeout)", "tool_timeout；cancelled=False"],
              ["确认 timeout", "20s", "Harness 的 confirm 等待线程", "confirmation denied / timeout"],
              ["修正次数", "max_repairs=2", "参数/工具错误回传后计数", "failed"],
              ["最终拒绝次数", "max_final_rejections=2", "submit_result 被 _check_final 拒绝后计数", "failed"],
          ],
          widths=[3.1, 4.4, 5.8, 3.8], font_size=7.8)

    p(doc, "成功标准不是模型自述，而是程序检查。核心检查如下（完整实现见 echomind/harness.py）：")
    code(doc, '''if criteria["require_song_ids"]:
    ids = action.get("song_ids")
    if not isinstance(ids, list) or not 4 <= len(ids) <= 8:
        return {"ok": False, "reason": "final.song_ids 需要 4–8 首"}
    unknown = [x for x in ids if x not in state.observed_songs]
    if unknown:
        return {"ok": False, "reason": "含未在 search_songs 结果中的 id: " + ...}
    # 每歌手 ≤2
if criteria["require_stats"] and not state.stats_seen:
    return {"ok": False, "reason": "没有成功调用 playlist_stats"}
if criteria["require_save"] and not state.save_seen:
    return {"ok": False, "reason": "没有成功执行 save_playlist"}''')
    p(doc, "模型行为存在波动：同一任务在界面 API 运行中多调用了一次 search_songs，变成 4 步/4 次工具（run-20261109-110219），但仍通过检查；CLI 运行是 3 步/3 次。报告保留这个差异，不把一次运行固定成“模型永远按三步走”。", before=4)


    # ---------------- 3.4 ----------------
    h2(doc, "3.4 运行时 Harness 设计与实现")
    p(doc, "Harness 是围绕模型和工具的外围程序，不对应一个新服务。它负责五件事：把任务目标、成功标准和工具结果组织成上下文；调用模型；解析并校验模型提出的动作；执行工具并处理确认/异常/超时；检查最终结果、写日志和返回状态。图和表分别给出结构与模块。")
    caption(doc, "图 3-2　Harness 运行时结构")
    figure(doc, ROOT / "docs" / "assets" / "harness-architecture.png", 16.2)
    caption(doc, "表 3-8　Harness 相关模块")
    table(doc,
          ["模块", "职责", "输入", "输出"],
          [
              ["echomind/tools.py", "ToolRegistry；Schema、白名单、权限、超时、幂等、预览", "工具名 + arguments", "ok/error 结果、elapsed_ms"],
              ["echomind/harness.py", "AgentHarness；循环、上下文、确认、限额、结果检查、日志", "goal、confirm、success_criteria", "status、trace、final、run_id"],
              ["echomind/llm.py", "CloudLLM；原生 tools/JSON 调用、超时/重试、usage、tool_calls", "messages + tools", "LLMResponse"],
              ["app.py", "HTTP 入口 /api/tools、/api/agent；同步运行并返回 JSON", "goal/max_steps/confirm", "Harness 结果"],
              ["lab6/run_agent.py", "CLI 入口；真实云端正常任务、保存任务、人工确认", "scenario/confirm", "终端 trace + JSON"],
              ["lab6/run_cases.py", "5 类测试证据；边界用脚本化模型模拟", "脚本动作", "cases/*.json、case_summary"],
              ["tests/test_harness.py", "工具/Harness 单元测试；正常、参数、异常、步数、超时、确认、脱敏", "unittest", "41 个测试中的 16 个"],
          ],
          widths=[3.8, 7.3, 3.4, 3.9], font_size=7.7)

    p(doc, "原生工具循环的核心代码如下（省略日志/异常分支）：")
    code(doc, '''response = llm.complete(messages, tools=tools.native_schemas(),
                        tool_choice="auto", json_mode=False, timeout=...)
if response.tool_calls:
    messages.append({"role": "assistant", "content": response.content,
                     "tool_calls": response.tool_calls})
    for call in response.tool_calls:
        name = call["function"]["name"]
        args = json.loads(call["function"]["arguments"])
        spec, normalized = registry.validate(name, args)   # 白名单 + Schema
        if spec.requires_confirmation:
            decision = confirm(preview)                     # 人工确认门
            if decision != "approved": continue
        result = registry.call(name, normalized)            # 超时/异常隔离
        messages.append({"role": "tool", "tool_call_id": call["id"],
                         "content": json.dumps(result, ensure_ascii=False)})
else:
    # 兼容模型直接输出 final JSON；否则失败
    action = parse_action(response.content)''')

    caption(doc, "表 3-9　上下文的消息结构")
    table(doc,
          ["角色 / 字段", "内容", "为什么需要"],
          [
              ["system", "工具使用规则、先 search → stats → submit、不得编造、保存需确认", "把任务边界与协议放在固定位置"],
              ["user", "goal + 成功标准 JSON + max_steps/时限", "模型知道要满足什么，但限制由 Harness 执行"],
              ["assistant", "content + tool_calls（工具名、arguments、call_id）", "保留模型提出的调用，便于下一轮和审计"],
              ["tool", "tool_call_id + 工具结果 JSON", "模型必须看到真实结果，不能只打印到控制台"],
              ["final", "answer + song_ids + save_skipped", "由程序检查后写入 run 记录"],
          ],
          widths=[3.4, 8.0, 4.5], font_size=8.0)
    p(doc, "人工确认门只对 requires_confirmation=True 的工具打开。save_playlist 的 preview 会展示标题、歌曲数、目标文件、同标题已有数量和 overwrite；确认回调可以返回同意、拒绝或超时。Harness 在调用工具之前等待确认，拒绝/超时都不会执行；拒绝后把 CONFIRMATION_DENIED 作为工具结果回传，模型被要求说明未保存并结束。", before=4)
    p(doc, "为什么不在提示词里写“最多 6 步”就够了：模型可以忽略或误判。Harness 在每次模型调用前检查 state.steps，在每次工具调用前检查 state.tool_calls，在每次进入循环时检查 monotonic 截止时间；这些是代码分支，不是自然语言约束。模型可以通过 submit_result 提出“完成”，但 _check_final 会拒绝不合法结果。")


    # ---------------- 3.5 ----------------
    h2(doc, "3.5 失败处理与可观测性")
    p(doc, "每次运行生成 run_id（时间 + 随机后缀），开始时记录 goal、success_criteria、provider/model；结束时记录 status、reason、steps、tool_calls、duration_ms、final、完整 trace 和 messages。摘要写入 logs/agent_runs.jsonl，完整记录写入 lab6/outputs/runs/<run_id>.json。日志中的 api_key/token/password 等键会在 _redact 中替换为 ***。")
    caption(doc, "表 3-10　失败类型、状态与处理")
    table(doc,
          ["失败类型", "触发方式", "Harness 行为", "最终状态"],
          [
              ["参数错误", "模型传 limit=99 / 未知标签 / 缺必填", "validate 在工具执行前拒绝，TOOL_ERROR 回传，模型修正", "继续；超过 max_repairs → failed"],
              ["未知工具", "模型调用不在白名单的名字", "unknown_tool，不执行", "TOOL_ERROR 回传"],
              ["工具异常", "工具处理函数抛异常", "捕获为 tool_exception，工具结果 ok=false", "有限次修正；超限 → failed"],
              ["工具超时", "future.result 超时", "tool_timeout；cancelled=false；不宣称后台线程已终止", "回传错误；写工具不自动重试"],
              ["步数/工具次数", "达到 max_steps / max_tool_calls", "在下一次模型/工具调用前停止", "step_limit / tool_limit"],
              ["总时限", "monotonic 截止时间到", "停止等待", "timeout"],
              ["人工拒绝/超时", "confirm 返回 reject/timeout", "不执行写工具；回传 CONFIRMATION_DENIED", "模型说明未保存并 final"],
              ["模型错误", "HTTP 4xx/5xx、超时、空内容", "记录 model_error；不把失败当完成", "model_error"],
              ["最终结果不合格", "_check_final 发现 id 不在候选/数量不对/缺统计", "FINAL_REJECTED 回传；有限次修正", "failed"],
          ],
          widths=[2.8, 4.9, 6.2, 3.4], font_size=7.7)

    caption(doc, "表 3-11　运行日志字段")
    table(doc,
          ["字段", "示例 / 说明"],
          [
              ["run_id", "run-20261109-105207-60a6d2"],
              ["started_at / ended_at / duration_ms", "2026-11-09T10:52:07+08:00；117640 ms"],
              ["goal", "任务目标（摘要到 160 字进入 JSONL，完整内容进 run 文件）"],
              ["status / reason", "completed / 最终结果满足成功标准；failed / 工具连续失败等"],
              ["steps / tool_calls", "3 / 3（submit_result 也计入工具调用）"],
              ["tools", "实际执行的工具事件；submit_result 由 final_check 记录，因此摘要 tools 只列 search/stats"],
              ["final_song_ids", "['s07','s15','s01','s08','s16','s14']"],
              ["provider / model", "cloud / gpt-oss-20b"],
              ["trace / messages", "完整事件序列和 native tool 消息；仅本地保存，不含密钥"],
          ],
          widths=[3.8, 12.4], font_size=8.1)
    p(doc, "一次成功运行的摘要如下（为便于排版，JSONL 原始行做了格式化；字段未改）：")
    success_line = next((l for l in log_lines if normal.get("run_id", "") in l), "")
    if success_line:
        code(doc, json.dumps(json.loads(success_line), ensure_ascii=False, indent=2)[:2400])
    p(doc, "一次模型错误（早期 JSON 协议 / 长提示词触发上游 400）也保留在日志中，说明失败不会被写成成功：")
    fail_line = next((l for l in log_lines if "model_error" in l and "gpt-oss" in l), "")
    if fail_line:
        code(doc, json.dumps(json.loads(fail_line), ensure_ascii=False, indent=2)[:1800])

    p(doc, "停止与取消的边界：cancel() 设置 threading.Event，Harness 在“下一次模型调用前/下一次工具调用前”检查；如果当前正在等待模型 HTTP 响应，只能等该次调用超时或返回后停止。工具超时也只是停止等待，Python 线程不保证被强制终止。因此对 save_playlist 这类可能修改数据的调用，超时后不能直接重试；应先检查 data/saved_playlists.json 是否已出现对应 playlist_id，并利用相同 title+song_ids 的幂等返回确认结果。报告不把“停止等待”写成“后台一定已停止”。", before=4)
    p(doc, "人工确认的失败安全：没有 confirm 回调时默认拒绝；回调返回值无法识别时按拒绝；等待超过 confirm_timeout 时按拒绝。写工具在确认前不会进入 ToolRegistry.call。这样即使前端/调用方忘记提供确认，也不会静默写入。")


    # ---------------- 3.6 ----------------
    h2(doc, "3.6 测试与结果分析")
    p(doc, "测试分两层：① 41 个自动化测试覆盖工具参数、RAG/Agent 回归、Harness 循环、边界和 API；② 真实云端正常任务 + 4 类边界证据。正常流程实际调用云端模型和工具；参数错误、工具异常、步数限制、确认同意/拒绝用脚本化模型或注入异常触发，表中明确标记“模拟触发”，不冒充真实模型。")
    caption(doc, "表 3-12　5 类测试与结果")
    rows = []
    labels = [
        ("normal", "正常完成", "真实云端", "生成 6 首歌单并统计，检查 3 步/3 工具/最终 id"),
        ("param_error", "参数错误", "模拟触发", "模型先给 limit=99，程序拒绝并回传 TOOL_ERROR，再修正"),
        ("tool_exception", "工具异常", "模拟触发", "search 工具抛 RuntimeError；应不崩溃、不把错误当成功"),
        ("step_limit", "步数限制", "模拟触发", "max_steps=1；一次 search 后应停止，不能 final"),
        ("confirm_approve", "人工确认：同意", "模拟触发", "save_playlist 前确认；同意后写入"),
        ("confirm_reject", "人工确认：拒绝", "模拟触发", "save_playlist 前拒绝；不得写入"),
    ]
    for key, label, mode, expected in labels:
        item = cases.get(key, {})
        rows.append([label, mode, expected, f"{item.get('status')} / {item.get('steps')} 步 / {item.get('tool_calls')} 工具",
                     short(item.get("reason", ""), 72)])
    table(doc, ["测试类", "触发", "预期", "实际", "判断依据"], rows,
          widths=[2.6, 2.2, 5.2, 4.2, 4.3], font_size=7.4)
    p(doc, "正常任务的结果、消息和工具参数保存在 lab6/outputs/real_normal.json；边界结果保存在 lab6/outputs/cases/ 与 case_summary.json。所有 run 都有独立 run_id、status、steps、tool_calls、duration_ms 和 trace。", size=9, color=GRAY, before=4)

    caption(doc, "表 3-13　运行记录摘要")
    rows = []
    for key, label in [("normal", "正常（真实云端）"), ("param_error", "参数错误"), ("tool_exception", "工具异常"),
                       ("step_limit", "步数限制"), ("confirm_approve", "确认同意"), ("confirm_reject", "确认拒绝")]:
        item = cases.get(key, {})
        rows.append([label, item.get("run_id", "—"), item.get("status", "—"), str(item.get("steps", "—")),
                     str(item.get("tool_calls", "—")), f"{item.get('duration_ms', 0)/1000:.1f}s",
                     short(item.get("reason", ""), 62)])
    table(doc, ["用例", "run_id", "status", "steps", "tools", "耗时", "reason"], rows,
          widths=[2.5, 5.1, 2.0, 1.1, 1.1, 1.4, 4.8], font_size=7.1)

    p(doc, "正常任务的实际过程：第 1 步 search_songs 返回 6 个候选（s07/s15/s01/s08/s16/s14）；第 2 步 playlist_stats 得到平均能量 35.0、BPM 60–96、6 位歌手、每歌手最多 1 首；第 3 步 submit_result 的 song_ids 全部来自候选，程序检查通过。该次调用总耗时 117.6s，主要耗在公共接口排队（单次模型 11.8s / 47.0s / 58.8s），不是工具执行；工具执行分别为 4ms 和 1ms。")
    p(doc, "参数错误用例中，模型第一次把 limit 写成 99；Harness 在调用 search 之前返回 out_of_range，把错误作为工具消息回传，模型随后改成合法 limit，最终 4 步完成。这个过程说明参数校验在程序层，而不是“希望模型遵守”。")
    p(doc, "工具异常用例把 search 处理函数替换为抛 RuntimeError；Harness 记录 tool_exception，模型连续请求同一工具 3 次后达到 max_repairs，最终 status=failed，没有把异常包装成“成功歌单”。步数限制用例 max_steps=1：模型第一步调用 search，执行后循环在下一次模型调用前停止，status=step_limit，没有 final。")
    p(doc, "确认用例：同意时 preview 显示“将把 6 首歌保存为《深夜专注》”，confirm 返回 approved，工具写入并通过最终检查；拒绝时 confirm 返回 rejected，工具没有执行，最终 answer 写“用户拒绝保存，未写入文件”，save_skipped=true，文件不存在。人工确认在工具执行前，不是事后提示。")
    p(doc, "同一正常任务在界面 API 运行中多调用了一次 search_songs（4 步/4 工具，run-20261109-110219-310c49），仍通过检查。这说明模型可能选择不同的工具路径；Harness 用成功标准兜底，而不是要求固定路径。也说明单次运行的步数不能写成模型的固定能力。", before=4)

    caption(doc, "图 3-3　Harness 运行记录回放界面（数据来自真实云端运行）")
    figure(doc, ROOT / "docs" / "assets" / "harness.png", 15.0)
    p(doc, "界面截图是运行记录回放：状态栏标明 [回放]，数据来自真实云端运行 run-20261109-105207-60a6d2；页面展示模型决策、工具参数/结果、最终检查和 final。实时运行时同一入口调用 POST /api/agent，图下方状态会显示 live run_id。", size=9, color=GRAY)

    caption(doc, "表 3-14　自动化测试覆盖（41 个，全部通过）")
    table(doc,
          ["测试范围", "数量", "代表用例", "结果"],
          [
              ["实验5 回归（Catalog/Knowledge/Planner/Playlist/Prompt/RAG/Agent/API）", "25", "曲库校验、检索、RAG 引用、/api/generate、/api/ask、/api/tools", "通过"],
              ["工具层 ToolTest", "7", "正确/错误参数、未知工具、未知歌曲、幂等/冲突、工具超时", "通过"],
              ["HarnessTest", "9", "正常完成、参数修正、工具异常、步数限制、总超时、确认同意/拒绝、脱敏、取消", "通过"],
              ["合计", "41", "python -m unittest discover -s tests -v", "OK"],
          ],
          widths=[7.4, 1.4, 6.0, 1.4], font_size=7.8)

    p(doc, "失败分析（按实验要求区分模型决策、参数、工具、检查规则和控制流程）：① 早期版本把完整工具 Schema 放进 system prompt，并要求 JSON 动作，云端在长提示词下返回 400 或只返回 reasoning；这不是工具错误，而是模型接口/协议选择问题，改为原生 tools 后稳定。② 参数错误用例暴露的是模型对 limit 范围的忽略，修正点在参数校验/反馈，不在工具实现。③ 工具异常用例暴露的是“工具会崩”，修正点在 Harness 的异常隔离和修正上限。④ 步数限制用例验证的是控制流程，不是模型是否聪明。⑤ 拒绝确认验证的是权限门，不是 final 文案。", before=4)
    p(doc, "局限：① 正常任务只有一次真实云端运行，模型路径可能波动（3/4 步）；② 公共接口有 30 秒限流和排队，耗时不能代表推理性能；③ 确认在 CLI/界面是“事前选择 + 运行”，不是运行中途弹窗；④ cancel 只能在检查点停止，正在等待的 HTTP 请求不能被强杀；⑤ 工具超时只停止等待，写操作需要靠幂等/文件核对；⑥ 没有多 Agent、长期记忆或真实音频。")


    # ---------------- 3.7 ----------------
    h2(doc, "3.7 接入个人软件与使用方式")
    p(doc, "实验6 的 Harness 作为 EchoMind 的独立入口接入，不替换实验5 已经验证的“RAG 歌单生成”主流程。主流程仍由 /api/generate 和 /api/ask 提供；Harness 通过 /api/agent 运行，也可以从命令行运行。这样既能把工具调用/确认/限额做完整，又不会为了实验6 破坏实验5 的 RAG 和界面。")
    caption(doc, "表 3-15　入口与职责")
    table(doc,
          ["入口", "用途", "关键参数", "返回 / 证据"],
          [
              ["GET /api/tools", "列出工具 Schema 与权限/超时", "—", "tools[]、requires_confirmation、timeout_ms"],
              ["POST /api/agent", "运行一次 Harness", "goal、max_steps、confirm（approve/reject）", "status、steps、tool_calls、trace、final、run_id"],
              ["GET /api/health", "查看工具和 Agent 默认限制", "—", "provider/model/tools/agent_defaults"],
              ["python lab6/run_agent.py", "CLI 正常运行/保存任务", "--scenario normal|save、--confirm", "终端 trace + lab6/outputs/*.json"],
              ["python lab6/run_cases.py", "生成 5 类测试证据", "—", "cases/*.json、case_summary.json"],
              ["Harness 页面标签", "查看运行轨迹/结果", "目标、最大步数、确认策略", "图 3-3；实时运行时调用 /api/agent"],
          ],
          widths=[3.4, 5.2, 4.2, 4.0], font_size=7.9)
    p(doc, "运行命令：")
    code(doc, '''cd ai-playlist
python app.py                 # 启动页面/API
# 离线不加模型调用时，可先看工具：
python lab6/check_tools.py

# 真实云端正常任务（需要网络；公共接口约 30 秒 1 次）
python lab6/run_agent.py --scenario normal --provider cloud --max-steps 6

# 保存任务：运行前选择确认
python lab6/run_agent.py --scenario save --confirm ask
python lab6/run_agent.py --scenario save --confirm reject

# 5 类测试证据
python lab6/run_cases.py
python -m unittest discover -s tests -v''')
    p(doc, "数据与权限：工具只读 data/songs.json；save_playlist 写入 data/saved_playlists.json（运行时生成，已在 .gitignore 中忽略）；不读取密钥、不访问 shell、不访问任意路径。API 的 confirm 是调用方在运行前给出的用户决定；CLI 的 ask 会打印 preview 并等待 20 秒，超时按拒绝。当前页面用下拉框预先选择同意/拒绝，属于“事前确认”，不是运行中弹窗；这一限制在 3.6/4 中如实说明。", before=4)
    p(doc, "是否用于个人软件：是。Harness 的 goal 直接使用 EchoMind 的曲库和“深夜写代码”场景；工具输出与实验5 的歌曲字段一致；保存结果可供后续歌单入口读取。没有把 Harness 强塞进主 RAG 流程，因为主流程的“规划—检索—文案”已经稳定，强行替换会引入不必要的回归风险。")
    p(doc, "后续改进：① 把确认做成运行中的 pending 状态 + 页面弹窗，并支持取消；② 把 active run 注册表接到 /api/agent/cancel，而不是只提供进程内 cancel()；③ 对写工具加幂等键/审计表，处理超时后的“状态不明”；④ 增加并发限制和每用户预算；⑤ 把工具 Schema 从代码生成到 /api/tools 并加版本号；⑥ 增加第二组真实模型运行，减少单次路径波动的影响。")

    # ---------------- 4 ----------------
    h1(doc, "4. 实验小结")
    p(doc, "完成情况：本次在 EchoMind 上实现了 4 个可运行工具（search_songs、playlist_stats、save_playlist、submit_result）、原生工具调用单 Agent、运行时 Harness、人工确认门、步数/工具/时限控制、结果检查和运行日志。41 个自动化测试全部通过；5 类测试（正常、参数错误、工具异常、步数限制、确认同意/拒绝）均有可复现证据；正常任务真实调用了云端 gpt-oss-20b 和真实工具，最终 3 步完成。")
    p(doc, "主要收获：")
    bullet(doc, "工具接口的重点不是“函数能跑”，而是“模型不能绕过程序”。Schema、白名单、权限、超时和确认都必须由 ToolRegistry/Harness 执行；提示词只是说明。")
    bullet(doc, "原生工具调用比自定义 JSON 文本协议更稳定。早期把完整 Schema 塞进 system prompt 并让模型输出 JSON 动作，长提示词下出现 400/只返回 reasoning；改用 OpenAI tools 后，模型返回 tool_calls，Harness 负责执行和回填，路径更清晰。")
    bullet(doc, "“完成”必须由程序检查。模型调用 submit_result 只代表提出结果；song_ids 来源、数量、每歌手上限、统计是否执行都要逐项验证，不能只看模型说“已完成”。")
    bullet(doc, "人工确认要放在执行之前，并且失败安全。拒绝/超时/无回调都不执行写工具；写操作还要考虑超时后的状态不明和幂等，不能直接重试。")
    bullet(doc, "可观测性让失败可解释。run_id、status、steps、tool_calls、duration、trace 能区分是模型决策、参数、工具、检查规则还是控制流程的问题。")
    p(doc, "局限：① 正常任务只做了一次真实云端运行，模型可能多调用一次 search（3/4 步）；② 公共接口限流使耗时达到 2 分钟量级，不能代表推理性能；③ 确认是运行前选择，不是实时弹窗；④ cancel 只在检查点生效，无法强杀正在等待的 HTTP 请求；⑤ 工具超时只停止等待，写操作需要人工/幂等核对；⑥ 未实现多 Agent、长期记忆、真实音频。")
    p(doc, "下一步：把确认改为 pending/恢复式交互，增加取消 API 和并发预算；为写操作增加审计与幂等键；补充更多真实模型运行和问题集；在不破坏实验5 RAG 的前提下，把 Harness 的统计/保存工具接到歌单页面。")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    print("saved", out_path)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tag", default="v2.1.0")
    parser.add_argument("--out", default=str(REPORT))
    args = parser.parse_args()
    build(args.commit, args.tag, Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

