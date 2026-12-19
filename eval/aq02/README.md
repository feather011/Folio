# AQ-02 第一轮 · 评测冻结与基线证据

2026-12-12 · 版本 folio-aq02-v1 · V1 代码 `94266eede782b58ecfd0fdfa31ab8a06821825f9`。本目录只含合成夹具、审核契约和离线取证。未发起正式模型实验，未得到本数据集的真实质量分数。旧实验保留在原位置。项目根目录下运行本文两个入口均不读取 Provider 凭证，不连接业务库。

- [评分及运行规程](RUBRIC.md) 与 [冻结清单](manifest.json)。清单自身 SHA-256 为 `d231f778387dec7b9dfc8db7c83e7bb96fb0890161faa7bbb6318796556d8bb0`。校验通过后还应与此值及冻结提交比对，不能用改过的清单认证新数据。
- [基线复现命令、完整代码与结果](REPRO.md)。它用本地 FunctionModel 对接实际服务，只用于确定性断言。持续集成后要增加目标行为测试，不能把原始反例的成功重放计作产品通过。
- [单次尝试数据契约](record.schema.json)。生产评测执行器尚待 Apply 接线。每次使用一个全新、只追加的 `.local/aq02/<campaign>/<variant>/<attempt_id>/`，原始脱敏事件、合成产物、逐断言评分和清单分别留存。禁止通过任务名、环境变量或路径覆盖其他实验。使用合成工作区导出，禁止业务历史和密钥入库。

## 离线完整性入口

```powershell
backend/.venv/Scripts/python.exe -B -X utf8 -c "from pathlib import Path; exec(Path('eval/aq02/README.md').read_text('utf-8').rsplit('~~~python', 1)[1].split('~~~')[0])"
```

校验清单的八份文件、JSON Schema、任务对应、作用域、证据位置、选区和重复次数，不输出留出题。检查未覆盖语义金标的独立人工复核。

~~~python
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from jsonschema import Draft202012Validator

base = Path("eval/aq02")
manifest = json.loads((base / "manifest.json").read_text("utf-8"))
def require(condition, where):
    if not condition:
        raise ValueError(where)

paths = {f"{s}/{k}.jsonl" for s in ("dev","hold") for k in ("pages","tasks","gold")}
require(set(manifest["files"]) == paths | {"RUBRIC.md","record.schema.json"}, "incomplete manifest")
for path, digest in manifest["files"].items():
    require(sha256((base / path).read_bytes()).hexdigest() == digest, path)
Draft202012Validator.check_schema(json.loads((base / "record.schema.json").read_text("utf-8")))

def read(part, name):
    data = [json.loads(line) for line in (base / part / (name + ".jsonl")).read_text("utf-8").splitlines()]
    require(len({row["id"] for row in data}) == len(data), "duplicate " + name)
    return {row["id"]: row for row in data}

seen, attempts, runs, calls = set(), 0, 0, 0
for part, prefix, n in (("dev","D",4),("hold","H",8)):
    pages, tasks, gold = (read(part, k) for k in ("pages","tasks","gold"))
    texts = {text for p in pages.values() for text in p["paragraphs"]}
    require(not (seen & texts), "overlapping corpus")
    seen |= texts
    require(len(pages) == 2*n and all(k.startswith(prefix) for k in pages), part)
    modes = {"R":"research","E":"editing","C":"curator"}
    require(set(tasks) == set(gold) == {prefix+m+str(i+1) for m in modes for i in range(n)}, part)
    require({k for k,g in gold.items() if g["core"]} == ({"DR1","DE1","DC3"} if part=="dev" else set()), part)
    for key, t in tasks.items():
        g, a = gold[key], t["agent"]
        require(a == modes[key[1]] and g["criteria"] and all(t["turns"]), key)
        require(len(t["turns"]) == (2 if "first" in g else 1), key)
        allowed = set(t["mentions"] or pages)
        require(allowed <= pages.keys(), key)
        for ref in g["evidence"] + g.get("first",[])[:1]:
            page, dot, index = ref.partition(".")
            require(page in allowed and (not dot or 1 <= int(index) <= len(pages[page]["paragraphs"])), key)
        require(("edit" in t) == (a == "editing"), key)
        if a == "editing":
            e = t["edit"]
            scope = e["scope"]
            require(scope in {"selection","cursor","page_local","whole","create"}, key)
            require(("page" in e) == (scope != "create"), key)
            if scope != "create":
                require(e["page"] in pages, key)
            if scope in ("cursor","selection"):
                paras = pages[e["page"]]["paragraphs"]
                require(1 <= e["paragraph"] <= len(paras), key)
                if scope == "selection":
                    require(paras[e["paragraph"]-1].count(e["selection"]) == 1, key)
        rep = 3 if g["core"] else 1
        attempts += rep
        runs += rep * len(t["turns"])
        calls += rep * len(t["turns"]) * {"research":13,"editing":25,"curator":12}[a]
    print(part, len(pages), dict(Counter(t["agent"] for t in tasks.values())))
require((attempts,runs,calls) == (42,44,726), "schedule")
print("attempts/runs/request-ceiling", attempts, runs, calls)
print("manifest", sha256((base / "manifest.json").read_bytes()).hexdigest())
~~~

## 下一步正式采集与比较

复用 `eval/final03/run_agents.py` 的真实 API 调用方式、索引就绪检查和 `budget_gate.py` 的逐次预留思想，隔离新入口及账本。旧脚本有固定数据、环境变量、模型名单和目录保护，不能直接指向 AQ。正式入口按 verify → seed → lock → run → review → compare 分步，同一批次只写一次配置。两臂锁定到同一输入和索引快照。除唯一处理因素，其他差异均取消同条件资格。封存结果和审核资料均不回送模型。

- 配置文件列出 SHA、生产源码是否有改动、未跟踪项是否参与运行、Python 和依赖锁、Provider 和实际返回模型版本、采样参数、Tokenizer、向量模型 digest、PG 和扩展、数据清单 Hash、索引与检索参数、工具设置、计费口径、重复日程和唯一处理因素。将可比较配置的排序 JSON 和索引清单分别散列，记录在每次尝试上。Git SHA 与明确声明的差异字段单独保存。模型版本无法验证时分列。
- 单次记录串联所有提问轮次与准备阶段，重试也计请求，区分工具开始、成功、业务拒绝、异常和未终结。超时和缺少回执保留空值和失败原因。正常终态不自动计为合格。证据文件列出每项断言、引用核查、对比快照、覆盖集合、确认操作、审核和分歧。费用与结果分账且独立保留。禁止对冻结留出用例做自动纠错重试。
- 条件匹配键为版本化数据、任务、重复序号、轮次、可比较配置和索引。模型的决策与计划路径是观测结果，不能筛掉成本高或失败的路径。全程按原有 Runtime 限制运行。正式评测未启动前先对假网关验证断网和中断续记，方法验证与正式结果分开。

## 费用计划和停止点

本阶段已用新增付费请求 **0**，本轮离线工作成本 **$0**。历史 FINAL-03 的 $20 累计上限及其余额未被重新分配。未确认本阶段的 Provider、固定模型版本、可用额度、请求与费用上限前，付费请求上限为 **0**。不更改已有配置，不将 OpenCode Go 视为已授权的正式评测渠道。

以下仅为容量规划，沿用旧评测压力预留输入 24,000、输出 4,096 和每百万输入 $1、输出 $3 的假设，非报价或授权。实际输入仍需在总量内扣除输出和 512 安全余量，生产默认配置不变。正式调用前核实价格上界、二次计费项、SDK 重试、是否消耗套餐与累计账本。若上界无法可靠确定则不出站。按真实出站尝试先扣足，再按可验证回执结算，未回执不释放。计划阶段最多另 1 次，普通执行上限 12、计划式 Editing 上限 24，工具上限 20 不变。下表按最不利的所有 Editing 均计划式估计，SDK 隐式重试也必须纳入同一闸门，不额外放量。

|每一代码版本|任务尝试 / Run|Research / Editing / Curator 的 Run|逻辑请求预留|按 $0.036288 每请求的压力值|
|---|---:|---:|---:|---:|
|首批开发 12 题各一次|12 / 13|5 / 4 / 4|213|$7.73|
|开发合计，含核心额外两次|18 / 19|7 / 6 / 6|313|$11.36|
|留出一次|24 / 25|9 / 8 / 8|413|$14.99|
|合计|42 / 44|16 / 14 / 14|726|$26.35|

上表第一行包含在第二行中。两臂最坏逻辑请求合计 1,452，压力值约 $52.69，不含任何额外实验。建议只先锁定开发基线，按已批准额度逐请求执行，剩余预留不足即停止并保留缺口，不追加预算、不改用较低标准。另需与同条件 V1 进行实际对照后才能归因。
