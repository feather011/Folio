# Proposal

## Why

Folio 个人版需要可复现的本机安装、数据保护和交付验收。FINAL-03 的质量限制随交付保留。

## What Changes

提供 Compose 本地栈、健康检查、空库升级、独立恢复演练、运维与验收说明。先审计现有服务，只修复能复现的问题。

## Capabilities

### New Capabilities

- `local-delivery`: 本机生命周期与可验证的数据恢复。

### Modified Capabilities

无。沿用 knowledge-workspace、knowledge-retrieval、agent-runtime、agent-governance 的业务约束。

## Impact

影响部署入口、配置、运维和验证文档。无新业务表、互联网发布或模型评测。
