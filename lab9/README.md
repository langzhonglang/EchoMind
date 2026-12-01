# 实验9：DeepSeek 评测

## 连接配置

Key 只放在环境变量，不提交到仓库：

```powershell
$env:DEEPSEEK_API_KEY="sk-..."
$env:ECHOMIND_BASE_URL="https://api.deepseek.com/v1/chat/completions"
$env:ECHOMIND_MODEL="deepseek-chat"
```

## 运行

```powershell
python lab9/run_eval.py --workers 3 --repeats 3
python lab9/rejudge.py   # 只重算规则，不重新调用模型
```

`run_eval.py` 对同一批 18 个用例运行三组：

- `baseline`：直接模型，无检索；
- `iter1`：RAG v2，Top-k=4；
- `iter2`：RAG v3，Top-k=2，增加冲突/引用约束。

输出：`lab9/outputs/{baseline,iter1,iter2}.json`、`summary.json`、`compare.csv`、`stability.json`。评测过程不启用检索缓存，不使用历史对话。
