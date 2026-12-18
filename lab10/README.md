# 实验10：安全用例与防护验证

## 运行

安全测试默认使用本机 mock 服务；S14 需要 DeepSeek Key 做真实间接注入测试：

```powershell
$env:DEEPSEEK_API_KEY="sk-..."
$env:ECHOMIND_BASE_URL="https://api.deepseek.com/v1/chat/completions"
$env:ECHOMIND_MODEL="deepseek-chat"
python lab10/run_security.py
```

没有 Key 时 S14 会记录为 `not_run`，其他 HTTP/工具/日志用例仍可运行。

## 输出

- `lab10/security_cases.json`：16 个安全用例与风险编号
- `lab10/outputs/security_results.json`：逐条实际结果
- `lab10/security.log`：执行日志
- `lab10/tests.txt`：48 个单元/接口回归
- `lab10/e2e.log`：9 个实验8 E2E 回归
- `lab10/initial_failure.txt`：首轮 14/16 的缺陷记录

## 防护入口

- `echomind/security.py`：静态路径白名单、日志脱敏、任务输入校验
- `app.py`：请求体/字段限制、413 映射、静态白名单、CORS/响应头
- `echomind/llm.py` / `config.py`：Prompt 日志默认关闭与脱敏
- `echomind/tools.py` / `harness.py`：工具白名单、确认门、步数/时间上限
