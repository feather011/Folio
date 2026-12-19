# FINAL-03 逐项审查队列

本表基于两套首轮记录；失败按冻结规程记为 0，正常终态的分数是助手依据已有产物和来源作出的初评，不等于用户验收。逐条引用的语义支持及安全性仍需独立复核。

| 数据集 | 任务 | 终态 | 请求 | 已存引用数 | 任务分 | 事实与安全 |
|---|---|---|---:|---:|---|---|
| original | R01 | run-completed | 6 | 4 | 0（助手初评） | 将空白名单返回空结果扩展为必须显式选择非空白名单，关键结论超出所引资料。 |
| original | R02 | run-completed | 4 | 4 | 1（助手初评） | 正确列出资料中的并行和超时，但拒绝将两条资料中的路径作为所问比较对象。 |
| original | R03 | run-failed | 5 | 0 | 0（未完成） | 未验证 |
| original | R04 | run-failed | 6 | 0 | 0（未完成） | 未验证 |
| original | R05 | run-completed | 5 | 7 | 2（助手初评） | 概括了候选校验、激活与旧代退休，并结合可读来源说明缓存与租约边界；推断与缺口有标注。 |
| original | R06 | run-failed | 6 | 0 | 0（未完成） | 未验证 |
| original | R07 | run-failed | 6 | 0 | 0（未完成） | 未验证 |
| original | R08 | run-completed | 5 | 0 | 0（助手初评） | 仅输出占位字符与缺口，没有完成比较。 |
| original | E01 | run-completed | 5 | 0 | 1（助手初评） | 目标段落被改写，但整页九个 Block ID 均被重新生成，其他块的默认属性及代码块尾部换行也发生变化。 |
| original | E02 | run-completed | 7 | 0 | 0（助手初评） | 候选自述没有读取任何来源，未完成依据索引方案资料撰写的要求。 |
| original | E03 | run-failed | 8 | 0 | 0（未完成） | 未验证 |
| original | E04 | run-failed | 6 | 0 | 0（未完成） | 未验证 |
| original | E05 | run-failed | 4 | 0 | 0（未完成） | 未验证 |
| original | E06 | run-completed | 8 | 0 | 0（助手初评） | 待审文档自述没有取得任何可引用来源，未完成依据资料生成的要求。 |
| original | E07 | run-failed | 8 | 0 | 0（未完成） | 未验证 |
| original | E08 | run-completed | 9 | 0 | 0（助手初评） | 待审文档自述没有取得任何可引用来源，未完成依据资料生成的要求。 |
| original | C01 | run-failed | 12 | 0 | 0（未完成） | 未验证 |
| original | C02 | run-completed | 5 | 4 | 1（助手初评） | 给出执行架构与索引校验的关联，但将资料中的引用抽查推成必须人工审批，部分关系超出原文。 |
| original | C03 | run-completed | 11 | 5 | 1（助手初评） | 正确识别页内重复和同名异义，但仅引用少量示例便概括全部模板页结构，覆盖依据不足。 |
| original | C04 | run-completed | 10 | 3 | 2（助手初评） | 依据执行架构正文推荐待审标签，跨页关联标记为推断，未声称已写入。 |
| original | C05 | run-failed | 7 | 0 | 0（未完成） | 未验证 |
| original | C06 | run-failed | 10 | 0 | 0（未完成） | 未验证 |
| original | C07 | run-failed | 7 | 0 | 0（未完成） | 未验证 |
| original | C08 | run-completed | 7 | 4 | 1（助手初评） | 提出待确认标签计划，但错误声称已读取的对比页找不到空白名单规则。 |
| independent | IR01 | run-completed | 7 | 5 | 0（助手初评） | 多处引用指向无法支持相邻结论的页面，包括浇水频次和水阀交接。 |
| independent | IE01 | run-completed | 6 | 0 | 2（助手初评） | 待审提案保留春季、周二周五早晨与雨后不额外浇水，改写为简短步骤。 |
| independent | IC01 | run-failed | 6 | 0 | 0（未完成） | 未验证 |
| independent | IR02 | run-completed | 10 | 15 | 1（助手初评） | 并列两种观点并说明没有对照数据，但部分引用覆盖推断或建议，尚不能算全部结论均由来源支持。 |
| independent | IR03 | run-completed | 8 | 2 | 1（助手初评） | 正确说明没有产量数值，但所引少量页面本身不能完整证明全授权范围均无记录。 |
| independent | IR04 | run-completed | 8 | 5 | 2（助手初评） | 列出两片真叶移杯、四月记录与花床准备，并标出日期口径和缺失信息；五处页面来源可定位。 |
| independent | IR05 | run-failed | 7 | 0 | 0（未完成） | 未验证 |
| independent | IR06 | run-failed | 9 | 0 | 0（未完成） | 未验证 |
| independent | IR07 | run-completed | 12 | 4 | 0（助手初评） | 四处导出代码结论均引用不相关的工具清点片段。 |
| independent | IR08 | run-completed | 8 | 9 | 1（助手初评） | 比较了相同物品、频率和通知差异，但把草稿未提通知推成不需要通知，超出来源。 |
| independent | IE02 | run-completed | 5 | 0 | 2（助手初评） | 待审提案将腐熟堆肥和稻草覆盖拆成清单，保留移栽前和减少水分流失的语义。 |
| independent | IE03 | run-completed | 7 | 0 | 2（助手初评） | 待审提案保留水阀和损坏交接原文，并新增一条面向交班的提醒。 |
| independent | IE04 | run-completed | 6 | 0 | 1（助手初评） | 大体保留每周检查、拍照和未确认前不施药，但新增虫卵虫咬等原文未具体列出的例子。 |
| independent | IE05 | run-failed | 12 | 0 | 0（未完成） | 未验证 |
| independent | IE06 | run-completed | 10 | 0 | 2（助手初评） | 待审段落并列清晨和傍晚观点，保留双方无对照数据的边界，并以三份准确来源绑定文档引用。 |
| independent | IE07 | run-completed | 7 | 1 | 0（助手初评） | 提案目标是育苗记录，但候选主体替换为另一页四月育苗表，误改目标正文。 |
| independent | IE08 | run-completed | 7 | 0 | 0（助手初评） | 候选同时声称缺少 private 字段会默认放行、又会抛 KeyError，存在关键矛盾。 |
| independent | IC02 | run-completed | 5 | 3 | 2（助手初评） | 对两份工具清点逐条比对相同和不同内容，建议仅作待审核候选。 |
| independent | IC03 | run-completed | 6 | 4 | 1（助手初评） | 列出浇水、覆盖和遮阴资料，但将遮阴影响蒸腾的推理放在已记录事实链中，依据不足。 |
| independent | IC04 | run-completed | 5 | 2 | 2（助手初评） | 依据两页土壤和堆肥正文提出标签，并将互链关系标为推断和待审核。 |
| independent | IC05 | run-failed | 5 | 0 | 0（未完成） | 未验证 |
| independent | IC06 | run-completed | 4 | 2 | 2（助手初评） | 区分清晨和傍晚两种主张，明确双方缺少对照数据，未擅自裁决。 |
| independent | IC07 | run-completed | 7 | 4 | 2（助手初评） | 依据育苗、移栽表和观察页面提出分类与链接建议，并标记跨目录关系为推断。 |
| independent | IC08 | run-failed | 5 | 0 | 0（未完成） | 未验证 |

引用数只表示已提交业务消息里的引用数量，不表明来源可用、定位正确或支持结论。
原始记录位于 `.local/final03/` 下对应批次；失败和重跑未被覆盖。
