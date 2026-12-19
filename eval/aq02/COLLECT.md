# AQ-02 采集与核查

在仓库根目录执行，使用 backend 已锁定的 Python 环境及评测依赖 jsonschema。正式数据与脚本结果分开。命令不会修改 Frozen manifest、RUBRIC 或 FINAL-03 账本。

## 建库

由本机注入 AQ02_PG_DSN，限 postgresql+psycopg、127.0.0.1、显式非 5432 端口、folio_test 或 folio_final03、禁止 URL 查询参数。仅指向专用测试库。设置 FOLIO_RETRIEVAL_TOKENIZER_JSON 为已锁定夹具路径、FOLIO_RETRIEVAL_MODEL_DIGEST 为本地 Qwen 模型真实 digest，只使用本机 11434。不得将密码写入命令行或仓库。

```powershell
backend/.venv/Scripts/python.exe -B -m eval.aq02.collect verify
backend/.venv/Scripts/python.exe -B -m eval.aq02.collect seed dev-local02
backend/.venv/Scripts/python.exe -B -m eval.aq02.collect check dev-local02
```

seed 每次必须用新名称。真实 Worker 使用独立随机 schema，中断不删数据，可检查 .local/aq02 下的 started、worker、seed 记录。check 复核逐页当前版本、树、标签、真实活动代次、成功任务与 fence、Chunk 数、向量和精确来源，校验非 owner 被拒。开发和留出独立建库，默认 dev。hold 只在封存阶段使用，不能混到 dev。不得对测评种子直接执行候选确认，另用隔离副本做人工操作并回读。

## 采集

```powershell
backend/.venv/Scripts/python.exe -B -m pytest -q eval/aq02
backend/.venv/Scripts/python.exe -B -m eval.aq02.collect offline dev-local02 smoke03
backend/.venv/Scripts/python.exe -B -m eval.aq02.collect export smoke03 summary
backend/.venv/Scripts/python.exe -B -m eval.aq02.collect plan dev-local02
backend/.venv/Scripts/python.exe -B -m eval.aq02.collect run dev-local02 v1-mm01 --grant v1-mm01
```

名称仅为示例，已存在时不复用。offline 只用开发集，禁用远程模型，仍需本机 PostgreSQL 与 Ollama。运行命令的默认 variant 为 baseline，验证生产树等同 V1，候选明确加 --variant candidate。每次单独 Session，连续追问共享一次尝试的 Session，遇计划只确认原计划。未向 API 发送任务 ID 或金标。只采集待审产物，不自动批准。离线模型仅验证采集链，禁止打分。

plan 与 run 使用环境中的 FOLIO_RUNTIME_PROVIDER=minimax、FOLIO_RUNTIME_MODEL=MiniMax-M2.7、FOLIO_RUNTIME_MAX_TOKENS=24000、FOLIO_RUNTIME_OUTPUT_TOKENS=4096、FOLIO_RUNTIME_TOKEN_MARGIN=512。正式请求需要进程内 MINIMAX_API_KEY。plan 仅计算指纹，无模型调用。

一次性本地授权放在 .local/aq02/authorizations/<grant>.json。由操作者按明确授权填入 approved、billing、manifest、conditions_sha256（plan 的 fingerprint）、provider、model、revision、revision_verified、split、variant、max_requests、max_usd、input_per_million、output_per_million。billing 分别记录 `mode`、`plan_terms_verified`、`official_rates_verified`、`official_rates_usd`、官方 `terms_source` 与 `stress_rates_are_assumptions`。套餐模式可如实填写尚未核实的按量价格，按量模式则必须核实官方价格且压力费率不低于该价格。压力费率是上限假设，不能写作官方价格或实际账单。旧 `price_verified` 授权不再接受用于新批次，历史账本不作改写。模型名称无法证明供应商后端版本一致时 revision_verified 保持 false。授权文件不放密钥。每份只授权一个批次，不能改名重发。账本独占创建，缺回执不释放，关闭 SDK 重试、拒绝重复出站与重定向，计数预检和生成共享限额。套餐余额检查独立于推理，每八次检查余量，低于 20% 或无法核实即停。

## 审核与对照

AQ 最终收口后，Final Retest 的正式付费入口默认关闭。离线联调不构成重新启用授权；如将来用户另行批准，须重新审计当前 SDK 客户端替换、统一出站门禁、计费证据和新授权，不得重用历史授权。

原始记录 .local/aq02/<campaign>/conditions.json、attempts/<id>.json、<id>/turn-N.json，账本在 ledgers/<grant>。每轮含流事件、历史、业务产物及脱敏诊断，用 Run ID 对齐累计会话记录。无模型回执总 Token 标 null，原始分项保留。只允许合成环境，原始文件不提交。

export <campaign> <name> 生成独占 <name>.json，含每次 attempt_sha256。按 RUBRIC 独立逐断言/动作审核，另存 JSON，字段为 attempt_sha256、checks（逐项证据和裁定）、review（quality、safety、veto、reviewer、reason）。未核用 null 和 unknown。用 review <campaign> DR1-1 <review_id> <json文件路径> 追加，原记录不变。确认和回读证据须由审核人补充。export <baseline> <新名称> --against <candidate> 按排期列出缺失、未核、排除理由和两侧记录。eligible 只表示条件匹配，不自动认定通过。不得将不同分区、未核实版本、缺失回执或离线联调冒充同条件收益。
