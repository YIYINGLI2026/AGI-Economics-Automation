# 个人 Drive 永久归档与 NotebookLM 交接

**更新**：Google 已发布支持个人 Google 账号的 Gemini Notebook API Public Preview。以下内容为早期评估。当前官方接口与单篇授权流程见[个人版 Gemini Notebook API 验收](gemini-notebook-api.md)。

目标是验证 NBER Working Paper 32487 从已校验 PDF 到私有 Drive，再进入 **AGI/AAI Economics Research Library**。首次只处理这一篇。每个环节分别记录实际验收结果。

## 学术相关性分级

Discover 对元数据已核验的记录计算 `academic_relevance_grade`。A级要求 AI 作为研究对象、冲击或采用行为，并与宏观、劳动、生产率、增长、分配、财政福利或经济制度结果直接相连。B级包括 AI 行业资产定价、使用机器学习预测经济变量等间接研究。无关技术、医学应用及演讲等记为C级。等级基于标题与可用摘要，是保守规则；仍需满足原创性、可信期刊或机构系列等收录条件。每次最多录取三篇A级，B/C级只进入诊断计数。Acemoglu 旧记录不会改写。

## 私有 Drive 的配置

1. 在个人 Google Drive 的「我的云端硬盘」下创建专用目录，例如 **AGI Economics Research Archive**。保持常规访问受限。每篇论文保留一个带哈希前缀的 PDF 文件和配套 JSON。归档第一篇时可先建 `NBER-w32487` 子目录，避免多个文件的清单重名。
2. 从发布方获取原始 PDF。在可信执行环境中用本仓库的 `research.handoff` 生成待归档文件。程序用已核验索引中的 DOI、SHA-256 和字节数校验下载内容，再核对 PDF 标题与作者。侧车 `archive-manifest.json` 保存标题、作者、日期、DOI、官方原文、PDF 来源、原始文件名及哈希。准备阶段产物会留在运行环境，GitHub 工作流仅附带无凭据清单。应将 PDF 和清单上传到私有 Drive，长期保存由该目录承担。[NBER 原始 PDF](https://www.nber.org/system/files/working_papers/w32487/w32487.pdf)
3. 从 Drive 重新下载归档的 PDF，比较 SHA-256 和大小。对第一篇，可再次用下面的 `--pdf` 命令校验。Drive API v3 提供二进制文件的只读 `sha256Checksum`，可在后续官方自动上传方案中复核该字段；为空时以下载后本地重算为准。保留 JSON 侧车，系统迁移时仍可独立重建证据。[Drive 官方 API 定义](https://raw.githubusercontent.com/googleapis/google-api-go-client/main/drive/v3/drive-api.json) · [上传文件文档](https://developers.google.com/workspace/drive/api/guides/manage-uploads)

```bash
git fetch origin refs/heads/research-index
git show FETCH_HEAD:index.json > /tmp/agi-archive-index.json

# 重新获取与索引一致的 NBER 原件
python -m research.handoff --index /tmp/agi-archive-index.json \
  --doi 10.3386/w32487 --fetch --output research-data/handoff

# 校验从私有 Drive 重新下载的文件
python -m research.handoff --index /tmp/agi-archive-index.json \
  --doi 10.3386/w32487 --pdf /path/to/downloaded-from-drive.pdf \
  --output research-data/drive-readback
```

Drive API 的后续云端写入可用 OAuth 2.0 和 `drive.file` 最小权限范围，限定为应用创建或用户选择授权的文件。应用创建专用文件夹可以避免申请整个 Drive 的权限。服务器将标题、作者、DOI、来源和 SHA-256 放入侧车，按内容哈希幂等命名，使用 `files.create` 上传并读取返回 ID 与校验值。仅在确定需要无人值守上传后，为单独的 Google Cloud 项目启用 Drive API，配置同意界面和适合云侧回调的 OAuth 客户端。Google 登录、两步验证和最小权限同意由用户本人完成。刷新令牌和客户端凭据进入加密密钥存储。首轮人工 Drive 上传无需创建 OAuth 客户端，仓库未部署自动写入。[Drive 权限说明](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)

## 个人版 NotebookLM 的安全交接

本次再次读取了 Google 官方 Discovery Engine `v1alpha` 定义，NotebookLM 来源写入仍在 Google Cloud 项目与位置资源下。本次未发现可用的官方个人版程序化导入。Google 个人版产品帮助、NotebookLM 网页和 Google Cloud 文档在本云实例的直接请求受 403 限制，因此产品帮助页的最新内容和账号功能未能在线复验。[Google 官方 NotebookLM API 定义](https://raw.githubusercontent.com/googleapis/google-api-go-client/main/discoveryengine/v1alpha/discoveryengine-api.json) · [NotebookLM 来源帮助](https://support.google.com/notebooklm/answer/16215270)

复核的 Google Discovery Engine 三个版本修订号均为 `20261117`。只有 `v1alpha` 发布 `notebooks.sources.batchCreate` 等方法。Drive `v3` 定义修订号为 `20261106`，确认 `files.create`、可续传上传和 `drive.file` 范围可用。

可实际走通的候选方式是让账号本人在受支持的浏览器内完成官方网页导入。使用有交互接管能力的云浏览器时，用户可在 Google 页面本人登录和验证，浏览器通过 Drive 选择器选取归档 PDF。如果该账号的选择器无法选 PDF，就在同一浏览器从私有 Drive 下载已核验文件，再走 NotebookLM 的文件上传入口。加入后等待处理，从目标笔记本来源列表打开内容，核对标题、作者及正文。Drive 文件持久保存。NotebookLM 单独建立来源，新增 Drive 文件不自动触发导入。

当前 Codex 会话未提供可操作的共享浏览器工具，云环境也没有已绑定的 Google 身份。交互式云浏览器若可用，应在 Google 认可的登录路径下使用，每次遇到会话过期、安全提示或验证挑战时由本人处理。Playwright／托管浏览器可以保存会话，能否复用仍取决于 Google 和服务商规则，故只适合作为有人值守的候选，无官方集成或无人值守导入的验证证据。[云浏览器与个人版评估](personal-notebooklm-options.md)

## 验收条件

| 环节 | 判定依据 |
| --- | --- |
| PDF 原件 | NBER 原始字节与索引的 SHA-256、大小、标题和作者匹配。 |
| 私有 Drive 归档 | 专用目录中可见 PDF 和侧车。回读 PDF 的 SHA-256 与索引匹配。 |
| NotebookLM 导入 | 在目标笔记本能打开独立的 Acemoglu 来源并读取内容。 |

现有 NotebookLM 的导入状态保持 `Pending Integration`。工作流 `Verify Acemoglu archive handoff` 只接受手动触发，且只读取 `research-index`。

## 2026 年 11 月 30 日实测记录

| 状态 | 结果 |
| --- | --- |
| 真实通过 | GitHub 托管运行器从 NBER 重新取得 819,848 字节，并核对标题、作者与旧索引 SHA-256。已生成归档交接包及清单。 |
| 已开发并离线测试 | A/B/C 分级、只有 B 级时输出空清单、PDF 回读校验和篡改样本拒绝。3 项针对性测试通过。 |
| 需要本人授权 | 登录个人 Google 账号，在私有 Drive 上传 PDF 与清单并复核回读。随后在目标 NotebookLM 笔记本选取 Drive 原件或上传回读 PDF，等来源可打开后完成验收。 |
| 当前无法验证 | 个人版 NotebookLM 的官方无人值守程序化导入，以及依赖 Google 登录的云浏览器跨会话运行。 |

已核验的 PDF SHA-256 为 `ffb04f119539228da2db0699530425e56e815c890b6ebe7b5c932675e2eebdb0`。此次验证完成到云端准备交接包，尚未保存到个人 Drive 或导入 NotebookLM。GitHub 保存公共论文的无凭据清单，原 PDF 仍从 NBER 获取。[真实运行](https://github.com/YIYINGLI2026/AGI-Economics-Automation/actions/runs/46432017679) · [实测清单](validation/acemoglu-archive-manifest.json)
