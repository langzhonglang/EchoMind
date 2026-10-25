# EchoMind 2.0 架构与调用说明

## 1. 系统上下文

```mermaid
flowchart LR
    U[用户] -->|自然语言 / 筛选| W[Web 前端]
    W -->|POST /api/generate| A[EchoMind 服务]
    W -->|POST /api/ask| A
    A -->|规划 / 回答| L[云端 LLM\nOpenAI 兼容]
    A --> K[知识库\n5 篇 Markdown]
    A --> C[曲库\n24 首虚构歌曲]
    A --> G[Agent 工具\n检索 / 重排 / 校验]
    A -->|JSON + 轨迹| W
    L -.不可用时.-> F[规则 fallback / 抽取式回答]
```

属于本软件：前端、HTTP 服务、Agent 编排、知识库、曲库、Prompt、测试。
属于外部依赖：云端 LLM 服务、运行环境网络。模型不直接访问文件系统；所有工具调用都在本地服务内完成。

## 2. 分层

| 层 | 文件 | 职责 |
| --- | --- | --- |
| 表示层 | `index.html`、`css/style.css`、`js/app.js`、`js/player.js` | 输入、标签、结果、问答、轨迹、播放器 |
| 接口层 | `app.py` | 路由、请求校验、大小限制、静态文件、错误码 |
| 编排层 | `echomind/agent.py` | 规划 → 工具调用 → 组装响应 → 轨迹 |
| AI 能力层 | `echomind/llm.py`、`prompts.py`、`rag.py` | 模型调用、Prompt、上下文、引用校验 |
| 领域层 | `echomind/planner.py`、`catalog.py`、`playlist.py`、`knowledge.py` | 画像、打分、多样性、检索 |
| 数据层 | `data/songs.json`、`knowledge/*.md`、`knowledge/index.json` | 曲库与知识库 |

依赖方向：表示层 → 接口层 → 编排层 → 领域/AI 层 → 数据。反向不依赖。

## 3. 核心流程

```mermaid
sequenceDiagram
    participant U as 用户
    participant W as 前端
    participant A as Agent
    participant L as LLM
    participant K as 知识库
    participant C as 曲库
    U->>W: 输入“深夜写代码，想安静的中文歌”
    W->>A: POST /api/generate
    A->>L: 规划 Prompt v2（JSON）
    L-->>A: intent=generate, moods, scenes, energy...
    A->>K: search_knowledge(query)
    K-->>A: Top-k 片段 + [K1..]
    A->>C: search_songs(profile)
    C-->>A: 候选 + 分数 + 理由
    A->>A: build_playlist（每歌手≤2，匹配度单调）
    A->>A: template compose + 引用白名单校验
    A-->>W: 歌单 + citations + agent_trace + metrics
    W-->>U: 列表 / 引用 / 轨迹
```

失败路径：

- LLM 超时/限流/坏 JSON → 规划 fallback（规则），`plan_fallback=true`；
- RAG 无片段或引用越界 → 明确“资料不足”或抽取式回答；
- 曲库为空/字段非法 → 启动时校验；候选为空 → `kind=error`；
- 输入空白 → 前端拦截；输入空泛 → `kind=clarify`；越权 → `kind=refusal`。

## 4. 数据对象

歌曲（`data/songs.json`）：`id/title/artist/album/duration/genre/moods/scenes/energy/tempo/era/lang/c1/c2`。

画像（规划输出）：`intent/query/moods/scenes/genres/lang/energy/tempo/count/confidence/clarification/reason/keywords`。

知识片段：`chunk_id/doc_id/doc_title/section/text/char_count/source/license/updated/path/score/lexical/coverage/vector`。

歌单曲目：歌曲字段 + `match/reasons/note/note_source`。

## 5. 接口与错误

| 接口 | 正常 | 错误 |
| --- | --- | --- |
| `POST /api/generate` | 200，`kind=playlist` | 400 非法 JSON；413 超长；500 内部错误 |
| `POST /api/ask` | 200，`kind=answer/insufficient` | 400 空问题；413 超长 |
| `GET /api/health` | 200，provider/模型/统计 | 服务未启动时前端提示 |
| `POST /api/knowledge/reload` | 200，新统计 | 500 |

统一错误体：`{"ok":false,"error":{"code","message"},"request_id"}`。

## 6. 职责划分

| 角色 | 负责 | 不负责 |
| --- | --- | --- |
| 用户 | 描述需求、选择标签、确认追问 | 不直接改曲库/知识库 |
| 普通程序 | 参数校验、检索、排序、数量/歌手约束、引用白名单 | 不做语义理解 |
| 模型 | 理解自然语言、输出画像 JSON、组织知识库回答 | 不直接选歌、不能增删歌曲、不能编造曲库事实 |
| 工具 | 知识检索、曲库检索、歌单构建、校验 | 不解释用户意图 |

## 7. 为什么不是“模型直接生成歌单”

模型直接生成歌单有三个问题：① 可能编造不存在的歌曲；② 无法保证每歌手数量、数量、匹配度单调等硬约束；③ 难以复现和测试。EchoMind 把模型限制在“规划”和“解释”两个位置，歌曲由确定性工具选择，因此可以用单元测试验证约束，也可以把失败限制在可解释的范围内。
