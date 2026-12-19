# Folio V1 交付说明

## 本机体验

本机已建立独立的 `folio-v1-delivery` Docker Compose 实例，入口为 http://127.0.0.1:5282/ 。此实例使用独立数据库卷，已配置 MiniMax-M2.7。

在项目根目录的 PowerShell 中复制本机访问令牌，然后在网页粘贴进入。

```powershell
(Get-Content .local/folio-v1-delivery/delivery.env | Where-Object { $_ -match '^FOLIO_LOCAL_ACCESS_TOKEN=' }).Split('=', 2)[1] | Set-Clipboard
```

令牌保存在本机私有文件中。使用完毕可执行 `Set-Clipboard -Value ''` 清空剪贴板。

```powershell
docker compose --env-file .local/folio-v1-delivery/delivery.env -p folio-v1-delivery ps -a
docker compose --env-file .local/folio-v1-delivery/delivery.env -p folio-v1-delivery stop
docker compose --env-file .local/folio-v1-delivery/delivery.env -p folio-v1-delivery up -d --no-build --wait --wait-timeout 180
```

此配置及令牌仅适用于本机。保留数据卷和配置文件。其他机器请按[本机安装手册](local-delivery.md)创建独立配置和镜像。

## 结构与功能

React 工作台提供知识树、页面编辑、标签、搜索、版本与回收站。FastAPI 管理权限及事务，PostgreSQL 保存知识与索引，Worker 通过 Ollama 生成向量。Pydantic AI 执行 Research、Editing、Curator 的工具循环，Folio 管理来源、版本和用户确认。详见[架构概览](../architecture/overview.md)。

## 验收与限制

本次独立实例的迁移退出码为 0，API、数据库、Worker 和网页健康。浏览器已验证登录、新建页面、编辑保存和刷新回读。前端构建通过，存在既有包体积告警。

用户自行管理模型供应商的套餐和账单。每次 Run 有本地可配置的压力费用上限，默认 1 美元，属于预算估算，不是供应商实际账单。上下文、调用次数与时长限制同样生效。Agent 质量验收未通过，引用及推断需人工核对，编辑和整理操作需检查后确认。RQE-02 已结束，历史质量结论保留。详见 [RQE-02 收口记录](../reports/research-claim-grounding/RQE-02-CLOSEOUT.md)。
