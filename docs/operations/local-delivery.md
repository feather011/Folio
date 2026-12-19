# Folio 个人版安装、备份与恢复

范围为 Windows + Docker Desktop 的 Linux 容器、本机 Ollama、单个可信操作系统用户。以下从仓库根目录使用 PowerShell。首次安装需要联网取得依赖，不会创建远程服务。不要将本机端口反向代理到公网。管理员、Docker 控制者及能读本机文件的人属于信任边界。

## 1. 准备

需要 Docker Engine 与 Compose v2 或更高、Python 3.12、Node 24、npm、Ollama。先确认 Docker 返回 Server 信息。既有安装请先备份，不能把空库初始化当成搬迁。默认项目名固定用 `folio-personal`，切勿复用其他系统的项目或卷。

```powershell
docker info --format '{{.ServerVersion}}'
docker compose version
ollama pull qwen3-embedding:0.6b-q8_0
(Invoke-RestMethod http://127.0.0.1:11434/api/tags).models | Select-Object name,digest
python deploy/init_local.py
```

已安装相同模型时跳过 pull。核对 digest 为 `ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`。模型标签漂移时不要为了通过健康检查修改指纹。宿主机 Ollama 由用户启动，Docker Desktop 应能经 host.docker.internal 访问它，无需发布端口到局域网。

初始化程序下载固定版本的 Qwen tokenizer 并验证 SHA-256。本地已有同一文件时可改用 `python deploy/init_local.py --tokenizer '文件路径'`。验证失败停止，不覆盖旧文件。程序按 [.env.example](../../.env.example) 生成独立的管理员密码、应用密码、本机令牌和 owner UUID。已有 .env 不改写，需自行核查缺项。随机密码为十六进制，避免 DSN 转义。不要直接公开 .env、docker inspect、展开的 compose config、截图中的令牌、Trace 或数据库备份。Windows 请对目录使用个人账户 ACL 和磁盘加密。不要把生成凭证填入前端环境变量。Shell 中同名变量优先于 .env。

## 2. 构建与启动

仅在干净检出目录执行 npm ci，它会重建 node_modules。依赖使用 package-lock.json、uv.lock 与文件哈希。先生成静态文件，再构建两个镜像。API、Worker 和一次性迁移共用 runtime 镜像。

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
docker compose -p folio-personal config --quiet
docker compose -p folio-personal build migrate web
docker compose -p folio-personal up -d --no-build --wait --wait-timeout 180
docker compose -p folio-personal ps -a
Invoke-RestMethod http://127.0.0.1:5280/api/health
```

每步成功再继续。若默认源下载受限，本次验证使用以下公开镜像源，保留包哈希和 Debian 签名验证。

```powershell
docker compose -p folio-personal build --build-arg PACKAGE_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple --build-arg DEBIAN_MIRROR=https://mirrors.tuna.tsinghua.edu.cn migrate web
```

数据库为 PostgreSQL 18。命名卷挂载在 /var/lib/postgresql，仅空卷运行 bootstrap.sql，安装 vector 和 pg_trgm，创建非超级用户 folio。迁移容器必须退出 0，其余四项应 healthy。缺失扩展或密码不匹配时先核查项目、卷、配置和迁移日志，不重置数据。Alembic 目标为当前代码的 head，本次为 0025。已有 SQLite 数据请单独遵循[离线迁移手册](sqlite-to-postgres.md)。

```powershell
docker compose -p folio-personal exec -T db psql -U folio -d folio -c 'SELECT * FROM alembic_version'
docker compose -p folio-personal exec -T db psql -U folio -d folio -c 'SELECT status,count(*) FROM index_jobs GROUP BY status'
(Get-Content .env | Where-Object { $_ -match '^FOLIO_LOCAL_ACCESS_TOKEN=' }).Split('=',2)[1] | Set-Clipboard
```

打开 [工作台](http://127.0.0.1:5280/)，粘贴令牌并进入。用完清空剪贴板。保留原 owner UUID，换 UUID 会看到另一份空工作区。对已泄露的令牌生成新随机值后仅重建 API。数据库密码变更还要同步数据库角色，不能只改 .env。

## 3. 运行和升级

- `/api/health` 只表明 workspace/postgresql 进程可达。Compose 还分别探测静态首页、数据库 SQL、API 对版本表的访问和 Worker 对 Ollama 的模型身份检查。它们不能证明索引任务已完成或付费模型可用。首次保存后核查 index_jobs；缺少模型或摘要错时先恢复固定依赖。无完整索引可能字面降级。
- Agent 的上下文、请求次数、工具调用次数和运行时长可通过 `.env` 中的 `FOLIO_RUNTIME_MAX_TOKENS`、`FOLIO_RUNTIME_MAX_REQUESTS`、`FOLIO_RUNTIME_MAX_TOOL_CALLS` 和 `FOLIO_RUNTIME_DEADLINE_MINUTES` 调整。`FOLIO_RUNTIME_MAX_COST_USD` 设置单次 Run 的本地压力费用上限，默认 1 美元，使用 `FOLIO_RUNTIME_INPUT_COST_RATE` 和 `FOLIO_RUNTIME_OUTPUT_COST_RATE` 计算预留。这是保守估算，实际计费以供应商账单为准。
- 未配置 Provider 时知识库可独立使用。关掉联网搜索仍可能把模型上下文发送到供应商。
- 关闭前保存浏览器内草稿，等待 Run 和索引任务结束。Worker 的 init 负责转发终止信号，不保证在途工作完成。意外中断依靠数据库租约和 fence 恢复领取。不要手改任务状态。升级先备份，再停服务，重建静态文件和镜像，最后 up。不要同时运行两个版本写同一个库。

```powershell
docker compose -p folio-personal stop
docker compose -p folio-personal up -d --no-build --wait --wait-timeout 180
docker compose -p folio-personal logs --tail 40 migrate api worker
```

## 4. 备份和恢复演练

备份前停止写入。工具使用 pg_dump 自定义格式、检查目录、生成相邻 SHA-256 文件。已有文件拒绝覆盖。仅使用自己生成且来源可信的备份，校验和不能验证上传者身份。归档包含正文、历史和索引，未加密。连同 .sha256 文件转存至加密介质，原 .env 另行加密保管。浏览器 IndexedDB 未保存草稿、Ollama 文件、外部密钥和运行中的模型调用不在数据库备份内。

```powershell
$dump = ".local/backups/folio-$(Get-Date -Format yyyyMMdd-HHmmss).dump"
docker compose -p folio-personal stop api worker
python deploy/database.py backup $dump --project folio-personal
docker compose -p folio-personal up -d --no-build --wait --wait-timeout 180
```

恢复必须选择从未使用的独立项目，沿用原 owner 配置，使用不同端口。先只启动 db，不先迁移。仅在备份程序成功且恢复命令退出码为 0 后启动其余服务。

```powershell
$env:FOLIO_PORT='5281'
docker compose -p folio-verify up -d --wait db
python deploy/database.py restore $dump --project folio-verify
if ($LASTEXITCODE -ne 0) { throw '恢复失败，保留原库并检查备份。' }
docker compose -p folio-verify build migrate web
docker compose -p folio-verify up -d --no-build --wait --wait-timeout 180
```

在 [独立恢复站](http://127.0.0.1:5281/) 核对 owner 对应工作区、笔记正文、版本历史、来源和检索结果。恢复拒绝非空库，以单事务还原，不自动切换原项目。演练完成后执行 `docker compose -p folio-verify stop`，再清除本次临时端口变量或关闭该终端。保留两个卷。旧版本回退须使用与备份匹配的代码和新的隔离项目，禁止直接用旧应用写已升级的卷。

开发用 SQLite 不使用本工具。先保存草稿并停写，使用 SQLite backup API 或 sqlite3 的 .backup 创建一致副本，另存校验并在新路径执行 integrity_check 和只读抽查。WAL 活动期间不要单拷主文件。
