# 可替换存储后端的经济学论文流水线

先搭建可单次运行的云端流程。输入是检索规则和时间窗口，输出是已核验的 PDF、带证据链的元数据和待导入清单。NotebookLM 是清单的可选目的地。仓库保存代码、无密钥配置与操作文档，PDF 和运行数据保存到专用存储。

## 模块接口与数据契约

| 模块 | 输入 → 输出 | 行为 |
| --- | --- | --- |
| `discover` | `QuerySpec, Checkpoint → CandidatePage` | 每个数据源独立分页，返回来源 ID、检索式、发现时间、原始记录引用和下页游标。首版用 Crossref `/works`，可限制 NBER DOI 前缀 `10.3386`。后续按需加 OpenAlex 或明确提供公开订阅的发布方。游标用于本次分页，跨次运行用每个源及查询的已提交时间水位和重叠窗口。 |
| `screen` | `Candidate, ScreeningPolicy → ScreeningDecision` | 在标题、摘要、关键词中同时要求 AI 概念和经济学问题。记录命中的规则、文献类型和筛选理由。AGI、AAI 缩写需结合全称或语境。分别标注同行评审论文、工作论文和其他版本。对摘要缺失、相关性不清或撤稿标记交人工复核。 |
| `verify` | `Candidate → VerifiedEdition / ReviewItem` | 优先用 DOI 注册记录核对标题、作者、年份、类型和标识符。用发布方页面核对工作论文号、版本和 PDF 链接。保留每项证据的来源 URL、取得时间以及冲突。元数据聚合站的模糊匹配只生成候选。工作论文年份、修订日期和正式发表日期分别保存。 |
| `download` | `VerifiedEdition, PdfLocation → DownloadedPdf / DownloadFailure` | 采用发布方或授权开放仓储提供的 PDF 链接。只走允许的 HTTPS 目的地并校验重定向，设置最大大小和超时。流式写临时文件，同时计算 SHA-256。核对响应、PDF 签名、文件可解析性及首页或文本中的标题和作者。损坏、疑似登录 HTML、付费墙、授权不明或无法核对的扫描件进入待处理队列。 |
| `deduplicate` | `VerifiedEdition, DownloadedPdf → ArchiveDecision` | DOI 正规化后建立版本级唯一索引，缺 DOI 时使用发布方命名空间＋编号。SHA-256 去除字节相同的文件。标题正规化＋首作者＋年份只作为候选匹配。工作论文和期刊版可同属一个 `Work` 并分别保留。相同 DOI 的新 PDF 若哈希变化，记录为待确认修订，保留原件。 |
| `archive` | `VerifiedEdition, DownloadedPdf → ArchiveReceipt` | 通过 `BlobStore.put_if_absent(sha256, stream)` 存放 PDF，通过 `Catalog.record_archive(edition, receipt)` 更新索引。可先用文件系统＋SQLite 开发，再换对象存储＋托管索引。归档成功才发布待导入条目。 |
| `export` | `ArchiveReceipt, Destination → DeliveryRecord` | 生成 CSV 或 JSONL 清单。每条包含论文键、标题、作者、年份、DOI、PDF 对象引用、哈希、出处、核验结论和归档时间。个人版 NotebookLM 由人工在网页确认后登记 `confirmed`。换目的地时新增适配器，沿用原始归档和证据。 |

检索词首版覆盖 artificial intelligence、generative AI、large language models、automation、AGI 和 AAI，并结合 productivity、labor markets、wages、economic growth、innovation、industrial organization 等主题。规则版本、收录来源及工作论文口径随运行记录保存。Crossref `from-index-date` 用于捕获索引更新，筛选新论文时另用首发日期。不要用查询排名或引用数单独判定论文质量。[Crossref REST API](https://github.com/CrossRef/rest-api-doc) · [OpenAlex 搜索文档](https://github.com/ourresearch/openalex-docs/blob/main/how-to-use-the-api/get-lists-of-entities/search-entities.md)

## 重跑与核验

- 目录中至少保留 `Work`、`Edition`、`Artifact`、`Evidence`、`Delivery` 和 `Checkpoint`。一个 `Edition` 可有多个带时间的 PDF 修订。归档前后分别记录身份核对和下载状态，导入状态独立于归档状态。
- 以 `sha256/<digest>.pdf` 作为不可变对象键，使用存储的条件创建。用数据库事务写入版本身份、对象引用及待导入条目。对象写入后若事务失败，重跑可按同一哈希接续。交付队列唯一键为目的地、版本键和哈希。需要人工确认的重复项保留原因。
- 每页候选须存入持久索引，或留下确定可重试的记录，再提交该页进度。一个完整窗口处理结束后推进时间水位。用重叠窗口吸收迟到记录，控制单源并发，遵守限流及 `Retry-After`，对网络错误和服务端短暂错误有限重试。付费墙及身份验证挑战进入待复核。
- 每次输出新发现数、核验数、归档数、复用数、修订数、待复核数和实际失败数。发布方响应、日志和清单均须避免出现凭据、访问令牌、带签名下载链接或浏览器状态。记录真实可核验的公开来源 URL。
- 基线用 Acemoglu（2024）的 NBER 32487，候选 DOI 为 `10.3386/w32487`。查询 Crossref 刊录记录与 NBER 页面，下载 PDF 并核对正文，再跑一次确认对象和待导入条目均未重复。另用测试夹具检查作者冲突、同 DOI 新版本、HTML 伪装 PDF、下载中断和归档后事务失败。当前实例的 Crossref 记录请求和 NBER PDF 下载返回代理 403，基线尚未执行成功。[Crossref 记录](https://api.crossref.org/works/10.3386/w32487) · [NBER 发布页](https://www.nber.org/papers/w32487)

## 可执行的云配置方案

以下是实施步骤。当前提交只保存设计和核验结果。

1. **定义首版的免费公开数据路径。** 在仓库实现 Python 单次任务，先支持 Crossref＋NBER，外部网络按适用的环境策略允许 `api.crossref.org` 与 `www.nber.org`。在非机密配置中写检索式、来源允许清单、总下载上限和运行模式。程序提供仅输出候选的模式，以及按指定 DOI 运行的模式。由运行环境提供需要的联系信息或今后接入的 API 凭据，日志统一脱敏。
2. **创建持久归档资源。** 在专用 Google Cloud 项目启用结算和 Cloud Run、Artifact Registry、Cloud Storage、Firestore 所需服务。选择适合数据及成本要求的区域，建立私有对象存储桶与 Firestore 数据库。为任务绑定专用服务账号，以 Cloud Run 的运行时身份访问存储和索引。仅在所需项目或资源范围授予读取对象、创建对象、写索引及日志的权限。仓库中无需服务账号密钥或个人 Google OAuth。将归档桶生命周期与运行日志保留期分别设置。初次运行设置预算提醒、运行超时和下载上限。[Cloud Run Jobs](https://cloud.google.com/run/docs/create-jobs) · [Cloud Run 服务身份](https://cloud.google.com/run/docs/configuring/jobs/service-identity)
3. **只执行一次云任务。** 构建并把镜像推到 Artifact Registry，以专用服务账号创建一个 Cloud Run Job，配置为单任务执行。环境变量提供归档桶、索引及查询规则位置，测试输入为 NBER 32487。通过 Cloud 控制台的 **Execute** 或 `gcloud run jobs execute JOB --region REGION --wait` 手动执行，复跑并检查归档对象、元数据证据及去重结果。Cloud Run 官方 `v2` 定义列出了 `jobs.run`。操作者需要构建／部署权限和执行 Job 权限。云计算、数据库读写及存储按用量计费，具体价格随区域与用量变化。[Cloud Run Jobs 执行](https://cloud.google.com/run/docs/execute/jobs) · [Google 官方 Cloud Run v2 定义](https://raw.githubusercontent.com/googleapis/google-api-go-client/main/run/v2/run-api.json)
4. **交付清单并手动导入。** 通过授权方式打开清单及 PDF，添加到指定的个人 NotebookLM，验证来源处理并登记结果。以后更换后端时，新增存储或交付适配器。若优先归档到自己的 Drive，可启用 Drive API，用户本人同意最小可用权限，例如应用自建文件使用 `drive.file`。云端后台访问需通过受支持的 OAuth 离线授权流程，在批准的密钥存储保管刷新令牌，遇到授权撤销或过期时转入待授权。Google 客户端文档说明外部且处于测试状态的应用通常会遇到七天刷新令牌有效期。Drive 仍需通过 NotebookLM 界面单独添加来源。[Drive OAuth 权限](https://developers.google.com/workspace/drive/api/guides/api-specific-auth) · [Google API 客户端 OAuth 说明](https://github.com/googleapis/google-api-nodejs-client#oauth2-client)

可用 GitHub Actions 的 `workflow_dispatch` 作为仅手动触发的另一种云运行入口。若借它部署或执行 Cloud Run，使用 GitHub OIDC 与 Google Workload Identity Federation 获得短期权限，限制到指定仓库及分支。工作区和 Actions artifacts 都不承担长期归档。GitHub 文档另提供 `schedule`，说明了延迟和公共仓库不活动导致停用的情况。每日调度在单篇导入验收前暂缓。[GitHub Actions 触发事件](https://github.com/github/docs/blob/main/content/actions/reference/workflows-and-actions/events-that-trigger-workflows.md#workflow_dispatch) · [Google Workload Identity Federation](https://cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines)
