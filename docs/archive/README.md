># 归档区

本目录存放**已落地**的历史文档。

## 归档规则

| 判定 | 处置 |
|---|---|
| 一次性实施计划（批次已全部完成） | 归档 |
| 诊断报告（结论已落到代码里） | 归档 |
| 批次设计稿（已实施完毕） | 归档 |
| 含现行口径的文档 | **先提炼进对应实时文档，再归档** |

## 读归档文档时的注意事项

- 归档文档**只作决策依据追溯**，不作为现状描述；
- 文档里的「现状」「已实施」等表述**停留在归档当时**，可能已被后续改动推翻；
- 归档文档内引用的 `docs/xxx.md` 路径按**归档当时**保留 —— 对应的原件就在本目录同名文件；
- 要看现行口径，回到 [docs/README.md](../README.md) 指向的实时文档。

## 清单

| 归档文档 | 提炼去向 |
|---|---|
| `algorithm-layering-plan.md` | `tuning-strategy.md`（分层铁律） |
| `l2-stage-strategy-design.md` | `tuning-strategy.md`（L2 阶段化策略口径） |
| `qualified-tuning-boundary.md` | `tuning-strategy.md`（合格态调机边界） |
| `mining-review-landing.md` | `mining.md`（挖掘与规则库现行口径） |
| `optimize-pipeline.md` | `optimize.md`（端到端链路） |
| `optimize-api-contract.md` | `optimize.md`（接口契约） |
| `tuning-round-lifecycle.md` | `optimize.md`（轮次数据模型） |
| `open-questions.md` | 已**完整并入** `open-questions.md`（未决口径清单一节） |
| `tuning-thinking-chain.md` | 已**完整并入** `open-questions.md`（思维链环节模型与待办一节） |
| `defect-level-downgrade-plan.md` | 已实施完毕，无现行口径需提炼 |
| `limit-domain-unification-plan.md` | 已实施完毕，无现行口径需提炼 |
| `param-precision-plan.md` | 已实施完毕，无现行口径需提炼 |
| `fuzzy-algorithm-diagnosis.md` | 诊断报告，结论已落到代码里 |
| `process-schema-design-notes.md` | 架构思路过程，结论已落到代码里 |
| `defect-position-redesign.md` | 「退役 DL 概念」的实施记录；现行口径已提炼进 `optimize.md` / `tuning-strategy.md`，后续设计见 [position-contract.md](position-contract.md) |
| `position-contract.md` | 「缺陷位置契约」的实施记录；现行口径已提炼进 `optimize.md` §九（对外契约）与 `tuning-strategy.md` §2.8.2（字段取值表） |
