# 个人版 NotebookLM 云端导入评估

**更新**：Google 已发布支持个人 Google 账号的 Gemini Notebook API Public Preview。以下内容为早期评估。当前官方接口与单篇授权流程见[个人版 Gemini Notebook API 验收](gemini-notebook-api.md)。

核验日期为 2026 年 11 月 30 日。目标笔记本为 **AGI/AAI Economics Research Library**，使用个人版 Google NotebookLM。

## 官方接口与 Google Drive

截至本次核验，**未发现 Google 为个人版 NotebookLM 发布官方支持的程序化新增来源接口**。Google Discovery Engine 官方定义中，包含 `notebooks.create`、`notebooks.get`、`notebooks.sources.batchCreate` 和 `notebooks.sources.get` 的是修订版 `20261117` 的 `v1alpha`。这批接口使用 Cloud 的 `projects/{project}/locations/{location}/notebooks/{notebook}` 资源路径。同修订版的 `v1` 和 `v1beta` 未列出这些方法。这些定义支持对 Enterprise 路径的判断，个人版产品帮助仍需在可访问 Google 的环境中复核。个人版无需为 NotebookLM 创建 Cloud 项目或 OAuth 客户端。[Google Discovery v1alpha](https://raw.githubusercontent.com/googleapis/google-api-go-client/main/discoveryengine/v1alpha/discoveryengine-api.json) · [v1](https://raw.githubusercontent.com/googleapis/google-api-go-client/main/discoveryengine/v1/discoveryengine-api.json) · [v1beta](https://raw.githubusercontent.com/googleapis/google-api-go-client/main/discoveryengine/v1beta/discoveryengine-api.json) · [NotebookLM 帮助中心](https://support.google.com/notebooklm/)

| 操作 | 证据及边界 |
| --- | --- |
| 在 Drive 新建、更新和查询文件 | Google Drive API `v3`（修订版 `20261106`）有 `files.create`、`files.update`、`changes.list`。这些操作管理 Drive 文件和变更记录。 |
| 刷新 NotebookLM 中已有的 Drive 来源 | 需要先在笔记本中建立该来源。Google 对受支持的 Drive 文件提供已有来源同步流程。触发方式、账号权限及格式取决于产品，需在目标账号实测。验证时分别检查 Google Docs 和 Drive PDF，保留原文件 ID。 |
| 监看 Drive 文件夹或自动导入新文件 | 没有找到 Google 为个人版 NotebookLM 提供的文件夹订阅或监听后自动新增来源机制。Drive 返回文件 ID 或变更事件，只能证明 Drive 操作成功。以笔记本中出现独立来源、处理完毕且内容可读作为入库证据。 |

Drive 可以作为归档后端或人工选取论文的入口。持续更新一份已导入的 Google 文档，可作为阅读清单的候选做法。验收仍按每篇论文的 PDF 独立来源计数。[Drive v3 官方定义](https://raw.githubusercontent.com/googleapis/google-api-go-client/main/drive/v3/drive-api.json) · [NotebookLM 来源帮助](https://support.google.com/notebooklm/answer/16215270)

## 云端浏览器与定时能力

当前会话未提供可操作共享浏览器的工具。也未取得名为 **ChatGPT Work Cloud Browser** 的可核验产品文档或账号功能说明；下表区分 ChatGPT agent、Codex Cloud 共享浏览器及可自行配置的云浏览器。

| 方案 | 登录持久性和安全 | 成本及稳定性 | 云端执行 |
| --- | --- | --- | --- |
| NotebookLM 官方网页，由用户操作 | Google 登录和两步验证由本人完成。会话有效期由 Google 决定。可从任意受支持设备访问。 | 无需额外购买浏览器服务，导入占用账号来源配额。界面执行是个人版的首选验收方式。 | 可在云桌面或用户浏览器手动导入。MacBook 无需保持开机。 |
| ChatGPT Work Cloud Browser／ChatGPT agent 候选 | 需要核对账户是否提供站点访问、接管登录、文件上传以及后续任务复用会话。登录、确认或安全提示可能需要本人介入。 | 取决于实际订阅和任务额度。浏览器能操作网页这项通用能力无法证明 NotebookLM 支持情况。 | 查验实际产品是否提供定时入口，以及定时运行是否能复用登录和访问归档 PDF。目前未核实。 |
| Codex Cloud 共享桌面 | 适合可接管的单次交互。跨任务、快照或重启的 Google 会话保留情况未验证。 | 使用云环境会话资源。交互是否可用取决于工具提供情况、出站网络和账号登录。 | 可作为单篇验证环境。把持续作业放在独立云运行器中。 |
| 自托管 Playwright＋云主机／持久卷 | Playwright 支持复用认证状态。持久卷需加密、限制访问，因为浏览器配置可包含可复用登录凭据。Google 会话可过期或被撤销。 | 计算、持久卷、运维费用。固定选择器比自由代理容易回归测试，表单和来源状态仍会随 UI 改变。 | 云任务可在无本机参与时启动。登录过期、多因素验证、安全提示或上传异常时暂停，等待人工处理。 |
| Browserbase 等托管浏览器 | Browserbase SDK 支持持久 Context，`persist` 默认关闭，`keepAlive` 与跨会话状态分别配置。服务商托管可复用浏览器状态，需核对权限、数据保留和会话回放。 | 计费取决于套餐、会话时长和并发。会话超时及 Google 是否允许登录需要实测。 | 用独立云运行器启动会话。浏览器服务本身的会话或 Context 能力不构成 NotebookLM 官方集成。 |

已读 OpenAI 官方 Agents SDK 的 GUI／浏览器工具及安全审查说明，该文档针对 API 开发工具。ChatGPT agent 的账户、站点和定时能力应以产品帮助及实际界面为准。Browserbase 和 Playwright 的证据只覆盖浏览器功能，个人 Google 登录、文件上传和 NotebookLM 导入仍未做账号级测试。费用为计费构成，尚未核实具体套餐报价。[OpenAI Agents SDK](https://github.com/openai/openai-agents-python/blob/main/docs/tools.md) · [ChatGPT agent 帮助](https://help.openai.com/en/articles/11752874-chatgpt-agent) · [ChatGPT Tasks 帮助](https://help.openai.com/en/articles/10291617-tasks-in-chatgpt) · [Playwright 登录状态](https://playwright.dev/docs/auth) · [Browserbase 会话参数](https://github.com/browserbase/sdk-python/blob/main/src/browserbase/types/session_create_params.py)

## 单次验收顺序

1. **个人版基线。** 由用户在 Google 页面登录并完成验证。下载 NBER 原始 PDF 后，在目标笔记本确认无重复，通过「添加来源 → 上传文件」导入，等待处理后打开来源核对标题、作者、编号与正文。记录日期、论文编号、来源类型和处理结果。导入完成以笔记本的独立来源为准。[Acemoglu（2024），NBER 32487](https://www.nber.org/papers/w32487) · [原始 PDF](https://www.nber.org/system/files/working_papers/w32487/w32487.pdf)
2. **Drive 行为验证。** 在临时测试笔记本中手动导入一份自己的测试 Google Docs 和一份测试 PDF。更新各自的原 Drive 文件并保留原文件 ID，分别观察刷新按钮、权限、内容变化及是否需要重导入。向同一 Drive 文件夹加入一份新 PDF，单独观察笔记本是否出现新来源。记录操作、版本和观察时间窗。有刷新功能只说明已有来源可刷新。
3. **可选浏览器验证。** 在能交互的云浏览器中，由本人接管 Google 登录，结束一次会话后从新的云会话打开测试笔记本，核对登录复用、文件交付和来源处理。测试只使用本人账号、指定笔记本和批准的文件。Google 拒绝登录、要求验证、提示异常、站点被产品禁用或结果不明确时暂停。禁用不需要的录屏和 trace，限制会话访问并在测试后关闭；让凭据留在经批准的凭据存储中。浏览器、开源脚本和扩展均须遵守 Google 与服务商规则。[Google 服务条款](https://policies.google.com/terms)

当前云实例对 Google 帮助、NotebookLM 网页、OpenAI 帮助和 NBER 下载的直接请求在出站代理收到了 `CONNECT 403`。这是本实例的网络结果。发布方在 GitHub 上的官方定义和文档可读。以上单篇导入、Drive 同步及浏览器跨会话操作均待实测。当前首选是先实施独立云端归档，用户按需手动把 PDF 导入 NotebookLM。[论文流水线设计](research-pipeline-design.md)
