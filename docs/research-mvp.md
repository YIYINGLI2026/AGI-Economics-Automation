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

第一条检索命令定向核验 Acemoglu（2024）*The Simple Macroeconomics of AI*，NBER Working Paper 32487。第二条命令发现近期论文，最多新增 3 篇，可通过 `--limit 1` 或 `--limit 2` 缩小范围。新论文不足时可以输出 0 篇。重跑已归档 DOI 会报告重复。默认在 `research-data/index.json` 持久保存索引，将验证通过的 PDF 写入 `research-data/pdf/<SHA-256>.pdf`。用 `--index`、`--pdf-dir` 可更改路径。删除本地文件或 Actions artifact 过期后，历史索引仍保留；若需要对同一篇论文重新下载，可使用单独的空索引作验证。

## 检索与核验

- Crossref 用主题与出版日期搜索，另用 `10.3386` 前缀补充 NBER。OpenAlex 提供搜索和引文数，可在运行环境设置 `OPENALEX_API_KEY`。CEPR 和 IZA 的发布列表提供额外候选，也可由 OpenAlex 发现系列页面。每个连接器查询少量候选，目标为每日小规模精选，覆盖率受源站索引和网页格式影响。
- 顺序为最近 7 日的正式期刊研究、最近 30 日的成果、近 3 年的高相关候选。第三层要求可信经济学期刊或研究机构，或 OpenAlex 报告至少 20 次引用。各层都要求相关主题和原创研究信号。医学诊断、工程性能及纯技术基准测试只有明确研究经济结果时才继续核验。筛选是保守规则，标题与摘要不足以确认相关性或原创性时跳过。仅有月或年时使用最早可能日期筛选；索引保留数据源原始日期精度。工作论文、预印本和期刊文献分别标记。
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

`total_candidates` 累计本次实际查询返回的候选条目，包含不同查询和时间层中的重复出现。其余候选计数按唯一标识统计。主要字段依次为 `unique_candidates`、`relevance_passed`、`verified`、`academic_rejections`、`network_blocked`、`pdf_downloads`、`duplicates` 和 `accepted`。缺少获准 PDF 链接、PDF 校验失败及因运行上限未评估的候选分别列出。通过元数据核验的候选仍可能因日期、原创性或下载失败落选。哈希重复可计为下载成功和重复，只有新归档合格论文计为最终入选。

新记录将未知引文数保存为 JSON `null`，来源明确返回的零引用保存为 `0`。工作论文系列使用独立的 `series` 字段，期刊名使用 `journal`。旧索引条目直接读取，历史值不推断或自动迁移。

离线测试使用构造的 NBER 元数据、发布页和 PDF 固定样本，验证整条代码路径、持久去重和失败处理。固定样本中的日期和 PDF 指纹仅用于测试。真实版面和元数据由在线命令验证。
