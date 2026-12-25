# EchoMind 2.0 · AI 个性化歌单生成器

EchoMind 是一个可运行的「自然语言 → 个性化歌单」应用。它用一个**真实的 LLM 规划器**理解用户状态，再由**本地 Agent 工具链**完成知识检索、曲库召回、多样性重排与输出校验，最后生成带匹配度、推荐理由和知识依据的歌单。

> 2.0 的重点不是播放器，而是 **LLM / Context / RAG / Agent**。播放器保留为辅助演示，不加载真实音频，界面上标注为“模拟试听”。

## 1. 从 1.1 到 2.0 改了什么

| 维度 | v1.1（旧版） | v2.0（本版） |
| --- | --- | --- |
| AI 能力 | 浏览器里的 26 条关键词规则，没有任何模型调用 | Python 服务端调用 OpenAI 兼容云端模型，输出结构化 JSON 并校验 |
| 架构 | 纯静态 HTML + JS | HTTP 服务 + Agent + LLM + RAG + 曲库/知识库模块 |
| 推荐 | 前端规则打分 | LLM 规划画像 → 工具检索 → 确定性重排；模型不直接决定歌曲 |
| 知识 | 无 | 5 篇自编策展资料、28 个带元数据片段、BM25 + 哈希向量混合检索 |
| 可解释 | 推荐理由 | 推荐理由 + Top-k 片段 + `[K1]` 引用 + 引用有效性校验 |
| 交互 | 歌单 + 播放器 | 歌单 / 知识问答 / Agent 运行轨迹三个视图 |
| 异常 | 空输入、空曲库、非法记录 | 另含 LLM 超时/限流/坏 JSON、引用越界、越权请求、检索无结果 |
| 测试 | 8 个前端用例 | 41 个 Python 单元/接口测试（含 16 个 Harness/工具） + 8 组直接模型/RAG 对比 |

## 2. 快速开始

要求：Python 3.10+。项目**没有第三方 Python 依赖**，只用标准库。

```bash
cd ai-playlist
python app.py
```

打开 <http://127.0.0.1:8765>。首次使用建议先看 `/api/health`，确认 Provider 与知识库片段数。

无网络或不想消耗云端额度时：

```bash
# Windows PowerShell
$env:ECHOMIND_PROVIDER='mock'
python app.py
```

`mock` 是离线规则 fallback，只用于演示和测试；界面会明确显示“离线规则模式 · 未调用云端”。

### 云端配置

复制 `.env.example` 为 `.env`，或直接设置环境变量：

```bash
ECHOMIND_PROVIDER=cloud
ECHOMIND_BASE_URL=https://text.pollinations.ai/openai
ECHOMIND_MODEL=openai-fast
# 如使用 DeepSeek / OpenAI 等兼容服务，改 BASE_URL/MODEL 并设置：
# ECHOMIND_API_KEY=sk-...
```

默认配置使用 Pollinations 的 OpenAI 兼容接口（模型 `gpt-oss-20b`，匿名额度约 30 秒 1 次）。课堂演示可换成自己的 DeepSeek、OpenAI 或其他兼容服务；密钥只从环境变量读取，不写入仓库，也不会出现在日志里。

## 3. 目录结构

```
ai-playlist/
├── app.py                     HTTP 服务、静态文件、/api 路由
├── echomind/
│   ├── config.py              环境配置（不落盘密钥）
│   ├── llm.py                 OpenAI 兼容调用、重试/限流、调用日志
│   ├── prompts.py             Prompt v1/v2、RAG、直接回答、文案模板
│   ├── planner.py             规划结果校验 + 规则 fallback
│   ├── catalog.py             24 首虚构曲库、字段校验、候选打分
│   ├── playlist.py            每歌手上限、匹配度单调、结构统计
│   ├── knowledge.py           Markdown 切分、BM25 + 哈希向量、Top-k
│   ├── rag.py                 检索 → 上下文 → 生成 → 引用校验
│   ├── agent.py               规划 → 3 个工具 → 文案/校验
│   └── textutil.py            标签归一化、中文 n-gram、JSON 提取
├── knowledge/                 5 篇自编资料 + 自动生成的 index.json
├── data/songs.json            24 首虚构歌曲（唯一数据源）
├── index.html / css / js      前端（无框架）
├── tests/test_core.py         25 个回归测试
├── tests/test_harness.py      16 个 Harness/工具测试
├── lab5/
│   ├── run_experiments.py     真实云端实验脚本
│   └── outputs/               每次运行的 JSON/CSV/Markdown 证据
├── logs/                      app.log、llm_calls.jsonl（运行时生成）
└── docs/                      架构与 Prompt 变更记录
```

## 4. Agent 工作流

```text
用户输入
  │
  ├─ plan（LLM，JSON 校验）── clarify / out_of_scope / generate
  │
  ├─ search_knowledge(query) ── Top-k 片段 + [K1] 编号
  ├─ search_songs(profile)  ── 24 首候选 + 可解释分数
  ├─ build_playlist(...)    ── 每歌手≤2、匹配度单调、结构统计
  └─ compose + validate     ── 标题/摘要/单曲理由，引用编号白名单
  │
  └─ 返回歌单 + 引用 + 运行轨迹 + token/耗时
```

LLM 只负责“理解需求”和“组织解释”，**不直接选歌、不能增删歌曲**。歌曲选择由本地工具完成，因此即使模型输出跑偏，歌单仍然受曲库、数量、歌手上限和匹配度约束。

## 5. 主要接口

| 方法 | 路径 | 输入 | 输出 |
| --- | --- | --- | --- |
| GET | `/api/health` | — | Provider、模型、知识库/曲库统计、最近错误 |
| POST | `/api/generate` | `{query, filters}` | `playlist / clarify / refusal` + `agent_trace` + `metrics` |
| POST | `/api/ask` | `{question, k}` | 回答、`citations`、Top-k 片段、`sufficient` |
| GET | `/api/knowledge` | — | 知识库统计 + 5 个片段样例 |
| GET | `/api/songs` | — | 曲库与校验统计 |
| POST | `/api/knowledge/reload` | — | 重新切分并重建索引 |

`filters` 结构：

```json
{
  "moods": ["深夜", "专注"],
  "scenes": ["学习"],
  "genres": [],
  "lang": "华语",
  "energy": 25,
  "energy_set": true,
  "count": 8,
  "variation": 0.42
}
```

## 6. 知识库与检索

- 资料：`knowledge/01`–`05`，全部为项目自编，来源/许可/更新日期写在 front matter 中。
- 切分：按 `##` 标题 + 句子边界，最大 320 字，不重叠；共有 5 篇、28 个片段。
- 检索：BM25（中文二元/三元组 + 英文词）与 768 维字符 n-gram 哈希向量做混合排序；`score = 0.45 × BM25 覆盖分 + 0.55 × cosine`，再叠加标题命中与元文档抑制。
- 门控：Top-1 分数低于 0.12 或 query 覆盖率低于 0.18 时，RAG 层不把资料交给模型编造；页面/API 的 `Agent.ask` 会按 `ECHOMIND_ASK_FALLBACK=1` 再调用一次直接回答 API，并明确标记“知识库未命中、无知识库引用”，可用 `ECHOMIND_ASK_FALLBACK=0` 关闭。
- 引用：上下文按 `[K1]…[K4]` 编号；回答后校验引用编号必须来自本次 Top-k，否则降级为抽取式回答。

重建索引：

```bash
python scripts/build_knowledge.py --show 5
```

## 7. 运行实验与测试

```bash
# 41 个单元/接口测试
python -m unittest discover -s tests -v

# 真实云端实验：Prompt v1/v2、知识库、RAG 链路、8 组对比
python lab5/run_experiments.py --mode all --provider cloud --interval 31

# 只跑一组快速验证
python lab5/run_experiments.py --mode compare --provider mock --limit 1
```

`lab5/outputs/` 会生成：

- `prompt_tests.json`：3 组输入 × Prompt v1/v2 的完整返回；
- `rag_chain.json`：问题、Top-k 片段、完整上下文、实际 messages、回答与引用；
- `comparison.json` / `.csv` / `.md`：8 组直接模型 vs RAG 的答案、耗时、token、引用有效性；
- `run_meta.json`：模型、参数、知识库/曲库统计。

## 8. 实验6：工具调用、Agent 与 Harness

在实验5 的 RAG 主流程之外，增加独立的工具型单 Agent 入口：

- `echomind/tools.py`：`search_songs`、`playlist_stats`、`save_playlist`、`submit_result`，含 JSON Schema、白名单、权限、超时和幂等；
- `echomind/harness.py`：原生 tools 循环、上下文、确认门、步数/工具/时限、结果检查、日志；
- `POST /api/agent`：同步运行，`confirm=approve|reject` 用于写工具确认；
- `GET /api/tools`：查看工具 Schema；
- 页面新增 `Harness` 标签，展示决策/工具/结果检查；`?harness_replay=1` 可回放已保存的真实运行记录。

```bash
python lab6/check_tools.py               # 工具正确/错误参数直测
python lab6/run_agent.py --scenario normal --provider cloud
python lab6/run_agent.py --scenario save --confirm ask
python lab6/run_cases.py                 # 5 类测试证据
python -m unittest discover -s tests -v  # 41 个测试
```

运行记录在 `lab6/outputs/runs/<run_id>.json`，摘要追加到 `logs/agent_runs.jsonl`；`save_playlist` 只写 `data/saved_playlists.json`（已忽略），默认拒绝，不静默写入。

## 9. 已知边界

- 曲库是 24 首**虚构**歌曲，不提供真实音频、歌词或下载；底部播放器是进度模拟，不是真实音频分析。
- 知识库只有 5 篇策展资料，不能回答具体歌曲的创作背景、歌词或真实艺人事实；这类问题应明确说“资料不足”。
- 引用校验目前做“编号必须来自本次 Top-k”的硬校验；片段是否真正支持每句结论，仍需人工抽查（报告 3.6 节记录）。
- 没有用户账户与长期偏好存储；`localStorage`/数据库属于后续迭代。
- 默认云端接口是公共免费额度，可能限流；课堂演示可换成自己的兼容服务。

## 10. 版本

- `v1.1.0`：旧版纯前端规则 Demo（播放器为主）。
- `v2.0.0`：LLM + RAG + Agent 重构，完成实验 5。
- `v2.1.0`：原生工具调用、单 Agent Harness、人工确认、5 类测试，完成实验 6。

所有歌曲、歌手、专辑均为虚构，仅用于课程实验。
