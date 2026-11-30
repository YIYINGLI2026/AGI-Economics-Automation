# 经济学论文检索最小可行系统

本版使用 Python、JSON 文件和仅手动触发的 GitHub Actions。详细的后端扩展设计是长期参考。当前只需仓库、可访问学术站点的运行器，以及用于 PDF 解析的 `pypdf`。

## 运行

在仓库根目录使用 Python 3.12。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m research --doi 10.3386/w32487
python -m research --limit 3
```

第一条检索命令定向核验 Acemoglu（2024）*The Simple Macroeconomics of AI*，NBER Working Paper 32487。第二条命令发现近期论文，最多收录 3 篇已核验论文，可通过 `--limit 1` 或 `--limit 2` 缩小范围。新论文不足时可以输出 0 篇。重跑已归档 DOI 会报告重复。默认在 `research-data/index.json` 持久保存索引，将验证通过的 PDF 写入 `research-data/pdf/<SHA-256>.pdf`。用 `--index`、`--pdf-dir` 可更改路径。删除本地文件或 Actions artifact 过期后，历史索引仍保留；若需要对同一篇论文重新下载，可使用单独的空索引作验证。

## 检索与核验

- Crossref 用主题与出版日期搜索，另用 `10.3386` 前缀补充 NBER。OpenAlex 提供搜索和引文数，可在运行环境设置 `OPENALEX_API_KEY`。CEPR 和 IZA 的发布列表提供额外候选，也可由 OpenAlex 发现系列页面。每个连接器查询少量候选，目标为每日小规模精选，覆盖率受源站索引和网页格式影响。
- 顺序为最近 7 日的研究、最近 30 日的成果、近 3 年的高相关候选。同一时间层优先期刊原创研究及可信经济学期刊和机构。各层均要求认可的经济学期刊或经核验的机构工作论文系列，有相关经济主题和原创研究信号。引文用于排序，不能替代来源资格。医学诊断、工程性能及纯技术基准测试只有明确研究经济结果时才继续核验。筛选是保守规则，标题与摘要不足以确认相关性或原创性时跳过。仅有月或年时使用最早可能日期筛选；索引保留数据源原始日期精度。工作论文、预印本和期刊文献分别标记。
- 优先查 Crossref 注册记录。若 Crossref 明确返回 HTTP 404，查询 DataCite。使用注册方的原文 URL、学术索引提供的发布方原文 URL，或有明确编号的官方库记录。NBER、CEPR、IZA、联储工作论文及带工作论文类型的 EconStor 条目可以用完整的官方库元数据核验。HTTP 403、超时和未放行域名计为访问受阻。注册元数据完整时仍可验证论文，再独立验证可取得的官方 PDF。保留核验来源，元数据冲突时跳过。
- 下载限于批准的 HTTPS 学术域名，默认 40 MiB 上限。检查完整长度、PDF 签名、文件尾、页面结构，并核对前两页的标题和第一作者。扫描文件、登录页面、损坏文件或校验不通过的文献留在下载失败或不可用状态。需要额外出版社域名时先确认其官方身份，用 `--allow-host` 明确放行。
- 索引以 DOI 或正式系列编号标识文献，标题、作者和年份辅助去重；Crossref 版本关系用于识别对应的预印本、工作论文与期刊版本。保留新增的正式版本记录；文件字节相同则重用 SHA-256。每条记录包含出版时间、期刊或系列、网址、主题、检索日期、下载状态及 NotebookLM 导入状态。
- NotebookLM 的导入状态为 `Pending Integration`，由独立模块定义。个人版阶段可从论文官方入口或 Actions 下载归档 PDF，并按界面手动导入。[个人版接入评估](personal-notebooklm-options.md)

## GitHub Actions 手动验收

1. 在仓库的 **Actions → Research smoke test → Run workflow** 选择默认分支。首次选 `acemoglu`。工作流先运行离线测试，再真正访问 Crossref 和 NBER。验证标题、作者、年份、下载状态和哈希后，按同一 DOI 重跑并比较索引字节。
2. 选 `discover` 测试各候选来源及筛选顺序。如 OpenAlex 要求授权，将自己的 key 加到 **Settings → Secrets and variables → Actions** 的 `OPENALEX_API_KEY`。所有查询都不可用时任务失败。可在工作流摘要或 `research-results/discover-report.json` 查看诊断统计。
3. 索引由当前工作流的 `GITHUB_TOKEN` 写入专用 `research-index` 分支。该分支与主分支代码分开。若仓库限制 Actions 写入，需允许此任务写入目标分支。工作流串行更新索引。PDF、索引快照和日志作为 `research-results` artifact 发布，保留 30 天。需要长期保留 PDF 时下载 artifact 到自己的归档位置。
4. 手动运行入口为 `workflow_dispatch`。单篇实际下载和 NotebookLM 验收之前保留手动执行方式。

## 网络与测试范围

单篇案例需要 `api.crossref.org` 和 `www.nber.org`。常规检索还需要 `api.openalex.org`、`api.datacite.org`、`cepr.org`、`www.iza.org`，以及发布页或 PDF 实际指向的已批准学术域名。核验无需把 DOI 交给 `doi.org` 重定向。云端 GitHub API 调用需要 `api.github.com`。环境网络白名单和程序的主机允许列表分别生效。

## Discover 诊断与索引兼容

`total_candidates` 累计本次实际查询返回的候选条目，包含不同查询和时间层中的重复出现。其余候选计数按唯一标识统计。主要字段依次为 `unique_candidates`、`relevance_passed`、`verified`、`academic_rejections`、`network_blocked`、`pdf_downloads`、`duplicates` 和 `accepted`。缺少获准 PDF 链接、PDF 校验失败及因运行上限未评估的候选分别列出。通过元数据核验的候选仍可能因日期、原创性或下载失败落选。哈希重复可计为下载成功和重复。最终入选以新增学术收录计数，PDF 下载独立统计。

`queries_by_source` 列出各来源成功的查询次数，`source_failures` 记录连接器停止前的原因，`access_reasons` 汇总候选级的访问障碍。Crossref 搜索结果已包含的 DOI 注册元数据直接用于核验，减少按 DOI 重复查询。Crossref 请求间隔至少约 0.5 秒。遇到 429 时，短暂等待后最多重试一次，等待时间过长则保留为访问障碍。

新记录将未知引文数保存为 JSON `null`，来源明确返回的零引用保存为 `0`。工作论文系列使用独立的 `series` 字段，期刊名使用 `journal`。旧索引条目直接读取，历史值不推断或自动迁移。

## 学术清单与 PDF 归档

Discover 对查询返回的相关候选完成核验后，最多收录 3 篇。选满后停止扩展时间范围。每层保留有限的来源查询结果，核验阶段取消旧版每层 50 条的截断。期刊原创研究、工作论文和预印本分开记录，演讲、社论和政策评论不进入原创研究清单。期刊类别依据出版社或 DOI 注册类型，无法独立证明单篇论文的同行评审过程。

- `verified-academic-literature.json` 是本次学术收录清单，包括原文链接和选择原因。四个独立字段为 `academic_screening_status`、`metadata_verification_status`、`pdf_download_status` 和 `notebooklm_import_status`。暂时没有可用 PDF 时，其状态为 `Pending Download`，仍会写入 `research-index`。旧索引条目按旧格式读取。
- `downloaded-pdf-archive.json` 是本次成功下载并验证的文件清单，包含 SHA-256、字节数和来源。每个 SHA-256 只列一次，同次下载的 PDF 位于 `pdf/`。两份清单在本地默认写入索引目录，在 Actions 中随 `research-results` 提供。没有结果时也会输出空清单。已收录论文通过 DOI 等标识去重。可用 `--doi` 重试已知 DOI 的待下载论文。
- PDF 优先尝试出版方直链和 NBER、CEPR、IZA 等官方版本，然后尝试 OpenAlex 标为开放获取、指向获准学术存储库的版本。跨站备用来源仍需核对 PDF 标题与作者、校验文件完整性与 SHA-256。来源受限、没有合法直链或验证失败时，留下原文链接与待下载原因。

## 学术收录与下载分离后的真实验证（2026 年 11 月 30 日）

19 项离线测试通过。GitHub Actions 真实 Discover 在临时分支运行，检查两份清单、临时索引中的收录状态和 Acemoglu 原记录的文件哈希。生产 `research-index` 未写回。[Actions 验证运行](https://github.com/YIYINGLI2026/AGI-Economics-Automation/actions/runs/46412974266)

| 结果 | 数量 |
| --- | ---: |
| 成功查询 | 31 |
| 总候选／唯一候选 | 240／231 |
| 元数据核验成功 | 103 |
| 未评估 | 0 |
| 学术清单 | 2 |
| 下载并通过校验的 PDF | 0 |

两篇均发布于最近 7 天，状态为 `Accepted`、`Verified`、`Pending Download` 和 `Pending Integration`。没有第三篇同时满足收录条件。

1. **Financial Fundamentals and Stock Prices of Chinese AI-Related Firms**，Jiake Li、Ke Wen、Lingfeng Deng，*The Singapore Economic Review*，2026 年 11 月 30 日。研究 AI 相关企业的财务基本面和股价，可用于理解 AI 企业的资本市场定价。[官方原文](https://www.worldscientific.com/doi/10.1142/S0217590826400217)
2. **Algorithmic peripheries and local economic development in Europe: AI command networks, policy grammar and dependent inclusion**，Stefan Raychev，*Local Economy*，2026 年 11 月 29 日。研究 AI 网络、政策与欧洲地方经济发展，可用于讨论技术扩散与经济机构。[官方原文](https://journals.sagepub.com/doi/10.1177/02690942261513715)

该次 OpenAlex 返回 429，CEPR 列表返回 403，IZA 列表地址返回 404。真实 PDF 归档清单为空。开放存储库备用下载及文件校验已用离线测试覆盖。

## 旧版基线（2026 年 11 月 30 日）

使用独立验证分支在 GitHub 托管运行器执行 Discover。运行读取生产索引，跳过写回步骤。离线测试 16 项通过，工作流静态检查通过。

| 指标 | 最终实测 |
| --- | ---: |
| 成功查询 | 61（Crossref 31，OpenAlex 30） |
| 总候选／唯一候选 | 475／391 |
| 通过经济学相关性筛选 | 112 |
| 完成元数据核验 | 93 |
| 学术原因拒绝 | 250 |
| 访问受阻 | 63 |
| 成功下载／重复／最终入选 | 0／0／0 |
| 没有获准 PDF 链接／未评估 | 3／75 |

上一次验证仅完成 13 次 Crossref 查询，429 影响后续 60 个候选。重用注册元数据并限制请求频率后，最终验证完成 31 次 Crossref 查询。CEPR 列表仍返回 403，当前 IZA 列表地址返回 404，另有 9 个候选的 PDF 请求受阻。运行成功表示查询、筛选和报告流程结束。最终没有新论文通过完整的下载验收。远端索引及 Acemoglu 记录未被验证流程改写。[最终 GitHub Actions 运行](https://github.com/YIYINGLI2026/AGI-Economics-Automation/actions/runs/46408744811) · [出现 Crossref 429 的验证运行](https://github.com/YIYINGLI2026/AGI-Economics-Automation/actions/runs/46408353238)

离线测试使用构造的 NBER 元数据、发布页和 PDF 固定样本，验证整条代码路径、持久去重和失败处理。固定样本中的日期和 PDF 指纹仅用于测试。真实版面和元数据由在线命令验证。
