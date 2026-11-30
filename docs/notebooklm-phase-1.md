# NotebookLM 第一阶段接入验证

**更新**：Google 已发布支持个人 Google 账号的 Gemini Notebook API Public Preview。以下内容为早期评估。当前官方接口与单篇授权流程见[个人版 Gemini Notebook API 验收](gemini-notebook-api.md)。

已确认目标笔记本使用个人版。后续方案及本次核验范围见[个人版 NotebookLM 云端导入评估](personal-notebooklm-options.md)。

目标是在现有的 **AGI/AAI Economics Research Library** 中添加并验证一篇论文。首次验收通过后再考虑定时任务。

## 2026 年 11 月 30 日的核实结果

| 项目 | 结果 |
| --- | --- |
| Google 官方 API 定义 | 已读取 Discovery Engine `v1alpha` 定义（修订版 `20261117`），确认存在 `notebooks.get`、`notebooks.listRecentlyViewed`、`notebooks.sources.batchCreate` 和 `notebooks.sources.get`。 |
| 现有笔记本与个人账号 | 尚未登录或查询目标笔记本。已核实的接口要求带项目和位置的资源名。当前没有官方依据表明普通个人版笔记本可以通过该接口访问。 |
| PDF 导入与验收 | 出站代理拒绝了 Google 产品文档和 NBER 的 HTTPS 连接。尚未在云端下载 PDF、上传来源或确认入库。 |

Google 官方定义列出的 OAuth scope 包括 `https://www.googleapis.com/auth/cloud-platform`。Scope 允许调用相应类别的 API，项目 IAM、产品授权和笔记本访问权仍需分别验证。新建 OAuth 客户端或给应用授权 Google Drive 范围，都无法为现有个人版笔记本赋予 Enterprise 项目资源身份。当前范围未找到个人版的官方写入 API，因此个人版采用网页中的「添加来源」。[Google 官方 Discovery API 定义](https://raw.githubusercontent.com/googleapis/google-api-go-client/main/discoveryengine/v1alpha/discoveryengine-api.json) · [NotebookLM 帮助中心](https://support.google.com/notebooklm/)

## 账号与授权

**现有笔记本在个人版。** 使用拥有编辑权限的 Google 账号登录，在网页中打开目标笔记本。登录、两步验证及 Google 提示的授权由账号本人完成。手动一次导入不需要 Google Cloud 项目、OAuth 客户端或 API 密钥，也不要求 MacBook 在导入完成后保持在线。[NotebookLM](https://notebooklm.google.com/) · [添加来源帮助](https://support.google.com/notebooklm/answer/16269187)

**仅当现有笔记本属于已开通 NotebookLM Enterprise 的项目时，才继续验证 API 路径。**

1. 在 Google Cloud 控制台选中承载该笔记本的项目。由项目管理员核对结算、Enterprise 订阅或席位、所需 API 和访问配置。按产品文档确认并启用 Discovery Engine API（`discoveryengine.googleapis.com`），记录项目编号和数据位置。普通 Google 账号是否可用，取决于该身份是否能按项目的身份配置获得产品授权和访问权。[Enterprise 设置文档](https://docs.cloud.google.com/gemini/enterprise/notebooklm-enterprise/docs/setup)
2. 管理员为执行身份授予产品要求的项目权限，并确认该身份可以编辑目标笔记本。用户在 Google 托管页面自行完成登录、多因素认证和同意。优先按官方示例使用 Google Cloud CLI 的用户登录完成单次验证。只有自建 OAuth 客户端的方案才需要另外配置 OAuth 同意界面、客户端类型、回调地址，以及测试模式下的测试用户。无人值守身份方案须先按 Enterprise 文档确认支持情况。[Google Cloud REST 身份验证](https://cloud.google.com/docs/authentication/rest) · [笔记本 API](https://docs.cloud.google.com/gemini/enterprise/notebooklm-enterprise/docs/api-notebooks)
3. 以项目、位置和 notebook ID 构造资源名 `projects/{project}/locations/{location}/notebooks/{notebook_id}`。调用 `notebooks.get`，确认返回标题为 **AGI/AAI Economics Research Library**，并检查现有来源。仅知道标题时，可先在 Enterprise 界面打开笔记本，然后用 `listRecentlyViewed` 辅助定位。它返回最近查看的笔记本，不能用空结果判断笔记本不存在。[笔记本 API](https://docs.cloud.google.com/gemini/enterprise/notebooklm-enterprise/docs/api-notebooks)
4. 按官方来源 API 文档核实该位置的文件上传端点、请求头和 PDF 格式要求，再上传下载到的原始 PDF 字节。Discovery 定义中的 `batchCreate` 包含网页 URL 等来源类型。若目标是归档指定 PDF，走文件上传流程，并用返回的来源资源名调用 `sources.get`；以 `settings.status` 为 `SOURCE_STATUS_COMPLETE` 作为处理完成的依据，同时确认该来源出现在目标笔记本中。提交请求成功或返回来源 ID 只证明请求到达了服务。[来源 API](https://docs.cloud.google.com/gemini/enterprise/notebooklm-enterprise/docs/api-notebook-sources) · [Google 官方 Discovery API 定义](https://raw.githubusercontent.com/googleapis/google-api-go-client/main/discoveryengine/v1alpha/discoveryengine-api.json)

账号所有者在 Google 页面操作。密码、访问令牌、刷新令牌、客户端密钥以及凭据文件应留在受授权的凭据存储中，避开仓库、聊天和日志。公开仓库中的验收记录只需包含日期、论文标识、导入方式和核验结果。

## 单篇验收

论文为 Daron Acemoglu（2024）*The Simple Macroeconomics of AI*，NBER Working Paper No. 32487。[NBER 论文页](https://www.nber.org/papers/w32487) · [NBER 原始 PDF](https://www.nber.org/system/files/working_papers/w32487/w32487.pdf)

1. 下载 PDF，打开并核对首页的标题、作者和工作论文编号。
2. 打开 **AGI/AAI Economics Research Library**，先查看是否已有这篇论文。个人版通过「添加来源 → 上传文件」选择下载的 PDF。Enterprise 使用上述已在项目上验证的文件上传流程。
3. 等待处理完成。在目标笔记本的来源列表打开新来源，确认内容包含预期的标题和作者。使用 API 时同时核对来源的完整资源路径和处理状态。验收结果需要实际观察到处理成功，并能打开或读取预期内容。

当前验收状态为 **待导入**。待核实的项目为目标笔记本版本、授权身份、PDF 下载、来源上传和内容读取。
