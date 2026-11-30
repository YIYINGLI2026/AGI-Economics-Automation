# 个人版 Gemini Notebook API 单篇验收

2026 年 11 月 30 日已确认 Google 的 **Gemini Notebook API Public Preview 支持个人 Google 账号**。Discovery 定义为 `notebook` API `v1`，修订号 `20261124`。Google Workspace 账号在该预览阶段不支持。此前仓库仅记录了 Enterprise 接口，当前个人版验证改用独立的 `notebook.googleapis.com`。[Overview](https://developers.google.com/notebook/docs) · [Quickstart](https://developers.google.com/notebook/docs/quickstart) · [Authentication](https://developers.google.com/notebook/docs/authentication) · [Sources](https://developers.google.com/notebook/docs/sources) · [REST Reference](https://developers.google.com/notebook/reference/rest) · [官方 Discovery JSON](https://notebook.googleapis.com/$discovery/rest?version=v1)

## 核对的 REST 方法

| 方法 | Google 官方路径与结果 |
| --- | --- |
| `ListNotebooks` | `GET /v1/notebooks`。分页查找 `displayName` 与目标标题完全相同的已有笔记本。 |
| `ListSources` | `GET /v1/notebooks/{notebook}/sources`。上传前检查可能的既有来源，上传后再次确认来源在目标笔记本。 |
| `UploadSource` | `POST /upload/v1/notebooks/{notebook}/sources:upload?uploadType=media&source.displayName=...`。内容类型为 `application/pdf`，发送未经转换的 PDF 字节。从响应的 `source.name` 取得来源资源。 |
| `GetSource` | `GET /v1/notebooks/{notebook}/sources/{source}`。轮询 `state`，以 `ACTIVE` 表示处理完成，`FAILED` 或 `DELETING` 停止。 |

四个接口均使用 OAuth 2.0 用户 Bearer 凭据及 API 启用项目的 `x-goog-user-project`。写入 scope 是 `https://www.googleapis.com/auth/notebook`；只读接口也接受 `https://www.googleapis.com/auth/notebook.readonly`。官方 `Source` JSON 提供显示名称、MIME 类型和状态，PDF 正文与作者需要在产品界面核对。[Notebooks REST](https://developers.google.com/notebook/reference/rest/v1/notebooks) · [Sources REST](https://developers.google.com/notebook/reference/rest/v1/notebooks.sources) · [官方 PDF 上传示例](https://developers.google.com/notebook/docs/sources)

## 本人授权和单次上传

1. 在 Google Cloud Console 用有项目启用权限的账号创建或选择一个项目，记下 **Project ID**。在 **APIs & Services → Library** 启用 **Gemini Notebook API**，服务 ID 为 `notebook.googleapis.com`。也可以在可信终端使用以下命令。执行请求的账号需要在该项目上拥有 `serviceusage.services.use` 权限。[Google Quickstart](https://developers.google.com/notebook/docs/quickstart)
2. 在你能亲自操作浏览器的可信终端使用 Google 官方 Quickstart 的 ADC 流程。两次浏览器操作均由你本人完成，尤其要用拥有目标笔记本编辑权的**个人 Google 账号**完成 ADC 的 Notebook 读写授权。以下命令将凭据存到 Cloud CLI 的本地配置目录，工作代码只使用 ADC 库。首次验收可使用 Quickstart 的 CLI OAuth 客户端。如果改为自己的桌面应用，再在 Google Auth Platform 配置 External audience、同意界面、测试用户和 Desktop OAuth 客户端，按官方 Authentication 指南授予同一 Notebook scope。[Google Authentication](https://developers.google.com/notebook/docs/authentication)

   ```bash
   PROJECT_ID='替换为实际项目ID'
   gcloud auth login
   gcloud services enable notebook.googleapis.com --project="$PROJECT_ID"
   gcloud auth application-default login \
     --scopes="https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/notebook"
   gcloud auth application-default set-quota-project "$PROJECT_ID"
   ```

   Google 登录、密码、两步验证、授权码、访问令牌、刷新令牌及客户端密钥都留在本人的 Google 页面和可信终端。执行时关闭命令追踪和 HTTP 调试。避免把 ADC 文件放入仓库，也无需导出或打印令牌。确保终端使用刚完成授权的本地用户 ADC。

3. 在仓库根目录安装单篇测试依赖并执行预检。预检只调用列表接口。找到一个标题完全匹配的 **AGI/AAI Economics Research Library** 才能继续。零个或多个匹配均停止。项目权限通过、目标存在及既有来源数分别从此步骤的结果确认。

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -r requirements-notebook.txt
   python -m research.notebook_upload --project "$PROJECT_ID"
   ```

4. 使用已核验的 819,848 字节 NBER 原始 PDF。若需要，重新从 NBER 取得原件。单次命令先校验已存的 SHA-256 和字节数，再检查目标来源列表。有匹配来源时只核验既有来源。有多个可能副本，或遇到传输结果不明确时，先在界面核对，避免重复上传。[原始 PDF](https://www.nber.org/system/files/working_papers/w32487/w32487.pdf) · [既有校验清单](validation/acemoglu-archive-manifest.json)

   ```bash
   python -m research.notebook_upload --project "$PROJECT_ID" --upload /path/to/w32487.pdf
   ```

5. 成功输出应显示 `source_state` 为 `ACTIVE` 且 `listed_in_target` 为 `true`。在 Google 的产品页面打开该笔记本中的来源，核对 *The Simple Macroeconomics of AI*、Daron Acemoglu 和可阅读的论文正文。只有收到本人核对结果，才把 DOI `10.3386/w32487` 的导入状态改为 `Imported`。命令本身不修改 Git 索引。分享诊断时只需结果字段，勿提供凭据或私有资源 ID。

## 经过的验证与未完成环节

- 受控 GitHub Actions 在不使用账号凭据的情况下读取了七个官方文档页面（均为 200）和官方 Discovery JSON。真实 `GET /v1/notebooks` 未附 OAuth 凭据时由 Google 返回 `401 UNAUTHENTICATED`。该结果确认官方服务和鉴权边界。[文档验证运行](https://github.com/YIYINGLI2026/AGI-Economics-Automation/actions/runs/46433601769) · [UploadSource 与 401 验证运行](https://github.com/YIYINGLI2026/AGI-Economics-Automation/actions/runs/46433804558)
- Codex 云实例请求上述文档和 API 时收到 `CONNECT tunnel failed, response 403`，发生在请求到达 Google 前。若在获准联网的终端收到带 Google JSON 错误状态的 403，再检查 OAuth scope、API 启用情况、配额项目与 `serviceusage.services.use` 权限。当前 Codex 实例需放行 `developers.google.com`、`notebook.googleapis.com` 才能直接查文档和使用 API。交互登录和令牌交换还需相应的 Google OAuth 域名。
- 本地离线检查覆盖分页、目标歧义、已存在来源、原件哈希拒绝、单次上传请求、状态查询和列表核验。真实账号的 Google Cloud 启用、授权后的列表、Acemoglu 上传及正文验收均尚待完成。远端 Acemoglu 仍为 `Pending Integration`。单篇验收前暂不配置定时或长期 OAuth 运行。
