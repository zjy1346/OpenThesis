# OpenThesis 3.5.3 · 用真实模型完成一次标准研究

工作流 `usable-model-output` · 2026-12-05 · 决策审批 APPROVED · 产品验收 PENDING

用户在本对话明确要求「认真开发3.5.3争取一次达成所有目标」，并授权在产品核心内重构。按上述授权实施本记录的四项目标。Acceptance: PENDING · User Test: PENDING · Upload Ready: NO · Publication: PENDING。

12 月 9 日候选包与本轮结果见[情景补问与现场测试交接](#情景补问与现场测试交接)。

## 为什么 3.5.2 没有交付

万华化学从桌面成功提交。商业、财务两次首轮回执均为 HTTP 200、`length`、候选正文为空。随后两次单字段补问仍截断且无有效修复；相对各自首轮，财务补问的输入字节增加 22.8%，商业增加 15.3%。四次端点上报共 179,269 输入及 40,960 输出 token，基础阶段接纳的分析节点为零。第五次反方请求发出后由 QA 主动取消，其远端结果、用量和费用未知。本次只证明了到取消时的表现。隔离目录中默认侧车启动、阶段稿桌面 HTML 导出和强制结束后重读已有正向证据。[独立 QA](../qa/independent/Codex-3.5.2-2026-12-05/CodexQA-3.5.2-Full-2026-12-05.md) · [逐请求记录](../../tmp/qa-3.5.2-codex/live-600309/call-budget-analysis.json)

单字段限定了模型应返回什么，却没有同样限定它要读什么。现行补问从完整上下文复制材料，展开引用后按分区筛选；执行器检查输入能否装下，未要求它比失败首轮小。首轮计划列 5,120，诊断预算为 10,240；源码中基础角色的预算依赖运行时是否识别为紧凑研究图，并另计推理预估。差异应沿实际请求验证。已有回执缺少可见答案与推理用量的拆分，空正文在哪一层产生仍待定位。[补问材料](../../src/openthesis/research_execution/repair_context.py) · [发送检查](../../src/openthesis/research_execution/model.py) · [预算计算](../../src/openthesis/research.py)

报告有近期财务数据，但缺失的部分也有可查的原件。万华 2025 年报第 84 页把归母净利润的科目名拆在两行，当期和比较列分别为 12,527,201,094.15 元和 13,033,066,612.84 元。只读检查 QA 副本的 `financial_facts` 表，2023 FY 有归母记录，2024、2025 FY 均无，两笔原值也未以其他科目入表。因此应从事实入库前查起。实际普通稿另有 11 处相同空章节提示。[年报摘录](../../tmp/qa-3.5.2-codex/source-600309-2025fy-profit-search.txt) · [实际阶段稿](../qa/independent/Codex-3.5.2-2026-12-05/CodexQA-3.5.2-600309-Partial-2026-12-05.md)

## 开发顺序

1. **先验证一次有用的真实出力。** 用万华冻结原件回放正式请求编译和网关，在接收、可见文本解析、字段校验、研究接纳四处记录同一次请求的结果。分别记计划值、实发预算字段与值、响应类型、可见文本长度、结束原因和接纳数量；缺失的供应商计数记未知，诊断只需结构及计数。覆盖有正文、仅推理无正文、流式有正文却未落入候选、截断但含可用字段四种回执。随后在获准端点的正常研究入口，用一个真实经营问题取得一条通过原页校验并能显示在报告里的判断，才扩大到完整研究。这个首轮结果由原任务复用，禁止另加每次启动都收费的探针。[网关](../../desktop/src-tauri/src/model_gateway.rs) · [回执处理](../../src/openthesis/research_execution/responses.py)
2. **把基础请求改小，把质量要求留在最终报告。** 首轮给出要回答的公司问题、同口径关键数字、必要原文及相关反证，让模型先交付可单独接纳的判断、依据与限制。复用既有职责、来源 ID、已验证数字和命名分析，后续只处理仍有材料可答的问题；允许合并能共用证据的问题。单字段补问从目标所需材料重新编译并去重，发送前比较实际编译后的输入字节。对于同一证据集的截断补问，必须小于对应失败首轮；若必要证据无法保留就停止该补问。首轮与补问均须保留反证、期间、单位和可解析原页引用。按原标准核对 18 项义务，逐项记录已回答、有依据的限制和仍开放；开放的关键问题继续使报告维持阶段状态。
3. **零进展由产品自己处理。** 两个基础角色均没有可接纳内容时，同一任务、同一路由最多额外尝试一次具备实质变化的恢复请求；已在途的同类恢复也消耗这一次额度。只有更小且材料充分的任务或已查实的响应适配修复才具备重试条件。调度与调用账本共用判定，并发派发时先登记额度。仍无接纳内容即保存阶段稿并暂停新的自动付费派发，界面说明已经取得什么、失败位置和用户可以采取的恢复动作。有有效基础判断则按依赖继续反方与综合。重开先消费已落盘回执，`remote_unknown` 留在原任务对账，禁止自动重发。保留用户模型、研究强度、思考设置、可选独立复核及总预算；不把 QA 的 12 次上限设为产品默认。[调用账本](../../src/openthesis/research_execution/call_budget.py) · [执行器](../../src/openthesis/research_execution/model.py)
4. **即使中断也交付可读事实。** 回放万华原始合并利润表，从候选行拼接、列归属、校验到入库逐段查明两笔归母数据的首次丢失点，按通用版式修复并验证同页少数股东损益不串列。单独核对 2026 季报的未闭合字段。报告区分合并净利润、归母净利润、单季与年初至今；引用管理层解释必须注明归属及适用指标。普通稿只汇总一次有实质影响的缺口，显示已有判断、关键待证事项与下一步，详细职责放到展开视图。用此次取消稿实际进入的路径检验桌面、HTML 和 Markdown，并保留真实完成状态。[财务科目](../../src/openthesis/financial_taxonomy.py) · [报告投影](../../src/openthesis/report_projection.py) · [报告文档](../../src/openthesis/report_document.py)

## 交付判定

| 顺序 | 可复查的通过条件 |
| --- | --- |
| 开发中途 | 用冻结的万华请求重现四次零进展；在 3.5.3 分别回放失败和有效正文。失败分支两次空基础回执后全任务额外派发不超过一次，零依赖成果时不派发反方，重启零重复。成功分支能保留已接纳判断并继续到综合。记录对照请求的字节、用量来源和接纳内容。上述回放之外另存一次真实首轮形成的判断及原页。 |
| 事实和阅读 | 两笔归母原值可由正式入口重建并逐页定位；合并净利润与少数股东列保持正确。万华同一阶段稿三种普通输出各只有一处集中缺口说明。沿用海康原件、既有 92 个财务点、银行历史稿、健康模型回执和迟到回执作为回归。 |
| **产品验收** | 冻结候选包后，从无启动覆盖的全新用户环境双击，经 GUI 配置已授权模型，选择一家未用于调优且资料充足的公司。默认标准档在事先约定的预算内自然完成，能读到经营判断、反证和下期跟踪项。亲自打开关键引用确认落到正确页，桌面导出、正常退出并重开同一报告，任务和普通正文完成状态一致。保留包哈希、同一任务账本、报告和读者实答；两名独立读者按 3.5.2 口径核对。取消、回放、阶段稿单列，任何缺失步骤标为待验。 |
| 效率结论 | 逐次记录发起到首条有据判断、到完整报告的墙钟时间、完整交付数/全部启动数及失败耗用。取得完整样本后再做既有三公司等质量配对；只有可复现的实测才支持节省声明。旧失败用例按与本路径的关系及同环境基线处理。[沿用验收口径](investor-research-delivery-3.5.2.md) |

本版范围集中于默认标准研究、输出接纳、必要财务修复及读稿路径。万华用于复现。在启动候选包验收前选定恒立液压（601100.SH）为留出样本。用户对已配置的模型端点及累计次数给予授权。本轮按任务独立记账，桌面验收采用默认标准档和默认自适应预算。

## 2026-12-05 开发与核查记录

| 范围 | 已执行的核查与结果 |
| --- | --- |
| 空正文与调度 | 用万华冻结的原件上下文分别走旧图和 353 图。注入空的 length 回执，353 两个基础首轮后仅一次补问，随后自行保存阶段稿，反方和综合均为零次。跨线程争抢恢复名额和强制重开由账本回归覆盖。旧图的模拟派发与独立 QA 当时取消的第五次实际请求分开记账。[本版失败回放](../../tmp/usable-model-output-353/zero-final/audit.json) · [旧图对照](../../tmp/usable-model-output-353/replay-old/audit.json) |
| 可见正文与预算 | 网关支持单段文字、多段有类型的文字及流式增量，保留截断回执。每个阶段记录计划、实发字段、预算、结束原因、可见字节和候选解析结果，以及经过本地校验的阶段节点。首轮与补交均保留原页链接和原单位。三轮万华均独立发起，分别走 3、12、8 次派发；各自均停在阶段稿。第二轮有一条远端结果未知，费用未知。[第一轮](../../tmp/usable-model-output-353/source-live1/audit.json) · [第二轮](../../tmp/usable-model-output-353/source-live2/audit.json) · [第三轮](../../tmp/usable-model-output-353/source-live3/audit.json) |
| 真实首轮判断与查源 | 第二轮商业首答进入万华报告。逐页核查 2025 年报第 23 页的新装置投产、固定资产增加和在建工程转固，第 26 页的产品及销售说明。报告将折旧及开工率列作对后续利润弹性的分析判断。该次报告耗时 876 秒，10 项已回答，8 项仍开放。第三轮输入规模进一步缩小，573 秒，9 项已回答，9 项仍开放。两者均不计完整交付。[实际报告](../../tmp/usable-model-output-353/source-live2/report.md) · [年报第 23 页](https://static.cninfo.com.cn/finalpage/2026-04-21/1225130793.PDF#page=23) · [第 26 页](https://static.cninfo.com.cn/finalpage/2026-04-21/1225130793.PDF#page=26) |
| 缺项与恢复 | 从第三轮发现综合补写名单只列四项。候选版改用与验收相同的研究义务目录，按已有来源和可信上游内容补交缺项，可共同回答的目标合并。混合引用正式财务单元格与披露原文时保留财务原页，依据不足的数字仍隔离。中芯国际的截断固定回执仅缺投资论点，首轮 31,286 字节，补问 25,725 字节，补交后无开放义务。[截断验证](../../tmp/usable-model-output-353/synthesis-check2.log) · [真实原回执本地复验](../../tmp/usable-model-output-353/local-receipts.json) |
| 回归 | 中芯国际、比亚迪、贵州茅台的健康固定回执每家单次启动、各四次基础及下游派发，三家均无开放义务。这组输入属于回放，不能用来推算供应商时延或费用。[三公司](../../tmp/usable-model-output-353/frozen-regression.log) · [请求与回执回归](../../tmp/usable-model-output-353/targeted-final.log) · [混合来源和数值回归](../../tmp/usable-model-output-353/mixed-tests.log) · [Rust](../../tmp/usable-model-output-353/rust-final.log) · [桌面](../../tmp/usable-model-output-353/frontend.log) |

Windows x64 构建基线为 `c2fc628bde0ad5f3afced544400e99059a55a9b3`。正式源码清单由 `scripts/generate-release-snapshot.py 3.5.3 usable-model-output` 生成，按构建输入目录、根文件规则和可追踪删除逐项计算 SHA-256。排除规则见脚本；用户数据库、披露缓存、密钥和本地测试日志不进入便携包。预期交付为 Windows x64 ZIP 及独立 SHA-256 文件。首次内部 ZIP 的 SHA-256 为 `ADFD7BA149CDE44C9B14D271218C5BE6B3DD9FEB90659E09E2625A4DA0BBC00B`，完整补写名单修复后重建。[快照规则](../../scripts/generate-release-snapshot.py) · [输入清单](usable-model-output-3.5.3-inputs.jsonl.gz)

**恒立测试所用候选包**使用 `scripts/package-desktop.ps1 -SignatureMode unsigned-test` 构建，43,300,351 字节，SHA-256 为 `DCEAA00D21265B0F4875D83530EA35C0B67903C9497CE0677F753AFC1EEC4F29`。三次独立冷启动成功，包内 PDF 核验通过，隐私扫描命中 0。用独立文件计算再次获得相同 SHA-256，解压并校验所有 ZIP 条目，通过包内 build-info 将清单绑定到 22,934 项输入，清单 SHA-256 为 `5c6c6c4339b717a071a694af03d80c932d7f708b996ec73664708bf164067c8c`。[恒立测试包存档](../../tmp/usable-model-output-353/heldout-17-of-18.zip) · [该包输入清单](../../tmp/usable-model-output-353/heldout-17-of-18-inputs.jsonl.gz) · [包与源码绑定](../../tmp/usable-model-output-353/artifact-binding.log) · [构建日志](../../tmp/usable-model-output-353/package.log)

**实际财务与阶段稿**。用 `FinancialIngestionEngine.ingest` 回放两份万华年报及 2026 三季报。2025、2024 年归母净利润分别为 12,527,201,094.15 和 13,033,066,612.84 元，合并净利润和少数股东损益分别核对且加总一致。2026 前三季度合并净利润 17,714,176,455.40 元、归母净利润 15,657,978,353.00 元，保留累计期间。恒立候选包在隔离数据库中重开 3.5.2 原取消任务，HTML 及 Markdown 均仅一处集中缺口提示、零处旧占位，继续原任务的动作可见，`cancelled / partial` 状态保留。[正式财务复建](../../tmp/investor-research-delivery-353/facts/full-ingest-replay.json) · [包内取消稿读回](../../tmp/usable-model-output-353/cancelled-wanhua/audit.json)

| 恒立候选包复核 | 2026-12-05，Windows x64，Asia/Shanghai |
| --- | --- |
| 原生桌面与输出 | 无启动覆盖打开该 ZIP 解压出的程序，用户已有 Windows 配置中关于页显示 3.5.3，随包侧车就绪。隔离副本的真实万华取消稿桌面普通视图显示同一条集中提示，旧占位为 0。通过原生保存对话框导出的 HTML 经统一换行后与侧车返回正文一致。首次并行打开历史副本曾遇空白窗口，另开独立 WebView 目录后复验成功。[默认启动](../../tmp/usable-model-output-353/default-version.json) · [历史副本桌面](../../tmp/usable-model-output-353/cancelled-screen.json) · [实际导出](../../tmp/usable-model-output-353/cancelled-wanhua/gui-export.html) |
| 重开与旧断言 | 完整重建空回执任务，原有三个派发 ID 前后相同。把五个旧用例改为使用持久回执正文及正式 journal 读回接口，保留对原候选内容、可改字段范围和次数的断言。带两份实际年报运行的包对应源码专项组 64/64 通过。[重开前后](../../tmp/usable-model-output-353/zero-restart-handoff/reopened.json) · [专项结果](../../tmp/usable-model-output-353/tests-with-originals.log) |
| 已有报告与原件 | 成品侧车重建海康 12 份原件，7 个复核值均命中，耗时 232.6 秒，模型调用 0。招商银行历史任务冷重开两次，三种语言的正文哈希在各自语言内一致，原页引用与阶段状态保留。[海康核对](../../tmp/usable-model-output-353/hikvision-independent-result/summary.json) · [银行重开](../../tmp/usable-model-output-353/bank-history-result.json) |
| 既有财务点 | 美的 32、格力 32、立讯 28，共 92 个逐项核对通过。[美的](../../tmp/usable-model-output-353/package-midea.log) · [格力](../../tmp/usable-model-output-353/package-gree.log) · [立讯](../../tmp/usable-model-output-353/package-luxshare.log) |

## 恒立液压的首次桌面研究与修复

恒立液压从空研究库的 Windows GUI 启动一次，读取 12 份披露，真实模型派发 8 次，15 分 28 秒后自然停在阶段稿。18 项中已回答 17 项，唯一开放项是估值敏感性。报告已能解释主机厂直销、认证关系以及应收与存货占款。抽查了 2025 年报第 13 页和 2026 三季报第 6 页。正常退出并重新打开同一任务，两次原生导出的 HTML 哈希相同。测试使用当前 Windows 用户和独立研究数据目录，沿用已配置的模型凭据。[真实报告](../../tmp/usable-model-output-353/heldout-result/report.html) · [逐项验收](../../tmp/usable-model-output-353/heldout-result/report-check.json) · [派发账本](../../tmp/usable-model-output-353/heldout-result/audit.json) · [重开导出](../../tmp/usable-model-output-353/heldout-result/gui.json)

宿主已计算出恒立的七行敏感性数据，综合模型却没有提交可核查的影响解释。修复后，首次综合与缺项补交共用同一组估值判断条件，附上已验经营现金流、资本开支和经营披露原件。宿主先合并已接纳的章节，再按逐项校验结果请求仍缺的解释。补交须经相同标准复验，只在开放项减少且旧项保留时接纳。进入历史页时自动更新列表。修复后预先选定未参与开发调优的宇通客车（600066.SH）进行下一轮桌面测试。

中芯国际、比亚迪、贵州茅台健康回执均在一次启动、四次派发内完成，覆盖分别为 16 项已答加 2 项有据限制、16 加 2、18 项已答。中芯的截断用例仅补交投资论点，请求从 31,889 字节降到 26,328 字节。桌面测试 374 项通过，1 项跳过。[三家公司回放](../../tmp/usable-model-output-353/round2/fixed.log) · [截断回放](../../tmp/usable-model-output-353/round2/truncation.log) · [桌面回归](../../tmp/usable-model-output-353/round2/frontend.log)

对恒立原任务另做一次聚焦实测，将相同披露和唯一开放问题提交给已配置的真实模型。模型已写完估值影响，随后在第五条引用记录处触及输出上限。校验器现可接收已闭合的目标字段和引用，排除未闭合的字段及未要求的章节，再核查整份报告。原回执本地重验从 17 项增至 18 项，未支持事实为 0，没有再次付费派发。此结果属于定点复验；恒立最初一次桌面运行仍记 17 项。该判断用到 2025 年报第 72 页经营现金流、第 73 页资本开支，并保留以后续现金流验证估值假设的条件。[原回执复验](../../tmp/usable-model-output-353/round2/hengli-focused/recovered.json) · [恒立年报第 72 页](https://static.cninfo.com.cn/finalpage/2026-04-21/1225127026.PDF#page=72) · [恒立年报第 73 页](https://static.cninfo.com.cn/finalpage/2026-04-21/1225127026.PDF#page=73)

## 宇通留出测试所用便携包

候选包是未签名的 Windows x64 ZIP，43,309,480 字节，SHA-256 为 `AB6C0CD203EEF740AFE92068A22638B687414971D914F3CF27F3605C3703DF7E`。冻结的 22,935 项构建输入清单 SHA-256 为 `b435d829302748bc33644bdec1eaeedbcdad6f1abe1956e9b8db6af23daaacc1`。归档每个成员和独立校验文件均已校验。[宇通测试包存档](../../tmp/usable-model-output-353/round2/yutong.zip) · [该包输入清单](../../tmp/usable-model-output-353/round2/yutong-inputs.jsonl.gz) · [包与源码绑定](../../tmp/usable-model-output-353/round2/artifact-binding.log) · [构建与包内验证](../../tmp/usable-model-output-353/round2/release-package.log)

| 检查 | 开发验收证据 |
| --- | --- |
| 回归与中断 | 实际年报参与的后端专项 134 项，另有 11 个子用例通过。空正文研究保存后重开，前后均为同三个派发 ID。新包内重开旧取消任务，HTML 和 Markdown 均仅一处集中缺口、零处旧占位，继续任务动作保留。[后端](../../tmp/usable-model-output-353/round2/regression-final.log) · [重开](../../tmp/usable-model-output-353/round2/zero-reopened/reopened.json) · [取消稿](../../tmp/usable-model-output-353/round2/cancelled-wanhua/audit.json) |
| 冷启动与默认配置 | 三次冷启动、包内 PDF 工作进程和隐私扫描通过。在原有 Windows 用户中清除所有启动覆盖后，关于页显示 3.5.3，程序使用随包侧车。[原生关于页](../../tmp/usable-model-output-353/round2/default-version.json) |
| 桌面启动异常 | 宇通测试首次打开研究页时 WebView 退出，提交前研究任务数为 0。WebView2 Crashpad 将访问异常定位在本机 RTSSHooks64.dll。保留原数据目录、同一个压缩包和 Windows 设置，重新启动后成功提交一次。[崩溃摘要](../../tmp/usable-model-output-353/round2/pre-submit-webview-diagnostic.json) · [实际提交](../../tmp/usable-model-output-353/round2/heldout-gui.launch.json) |
| 财务原件与历史 | 重新以此 ZIP 的侧车复核美的 32、格力 32、立讯 28 个财务点，92/92 相符。海康 12 份原件的 7 个核对值全部匹配，0 次模型调用。招商银行历史报告重开两次，每种语言各自的输出哈希稳定。[美的](../../tmp/usable-model-output-353/round2/package-midea.log) · [格力](../../tmp/usable-model-output-353/round2/package-gree.log) · [立讯](../../tmp/usable-model-output-353/round2/package-luxshare.log) · [海康](../../tmp/usable-model-output-353/round2/hikvision-independent-result/summary.json) · [银行](../../tmp/usable-model-output-353/round2/bank-history-result.json) |

| 宇通实际结果 | 一次启动读取 12 份披露，耗时 16 分 49 秒，8 次端点派发。最终 14 项已答、4 项开放，任务、读回和导出均为阶段稿。正常退出后重开同一任务，两次桌面导出的 HTML 逐字节一致。两个基础首答均截断且无正文。商业补问首先形成可用材料；反方与综合自动继续。估值敏感性及当前价格隐含预期均已答。[实际导出](../../tmp/usable-model-output-353/round2/heldout-result/report.html) · [18 项结果](../../tmp/usable-model-output-353/round2/heldout-result/report-check.json) · [账本](../../tmp/usable-model-output-353/round2/heldout-result/audit.json) · [重开](../../tmp/usable-model-output-353/round2/heldout-result/gui.json) |

经营引用抽读了宇通 2025 年年报第 9 页。销量行业第一是公司披露的判断，其适用范围为大中型客车，截至该年报期末。2026 三季报第 2 页分别把单季经营净现金变化归因于销售回款、把前三季累计变化归因于购货现金支出下降；第 9 页为未经审计的 1—9 月合并现金流量表。首份报告保留了年报净利润与现金流背离，但 2025 年合并营业收入缺失，部分当期可比数据未展示。[年报第 9 页](https://static.cninfo.com.cn/finalpage/2026-03-31/1225050742.PDF#page=9) · [三季报第 2 页](../../tmp/usable-model-output-353/round2/yutong-q3-page-2.png) · [三季报第 9 页](../../tmp/usable-model-output-353/round2/yutong-q3-page-9.png)

## 2026-12-06 后续验证

宇通正式输出中仍开放的四项为历史财务、三种情景、跟踪指标和未解问题。修复先保留已获来源的逐条问题与跟踪动作，并交原校验器逐条复验；综合请求辨别概述与完整三种情景；估值材料以同一请求内的来源 ID 指向已有原文，避免重复发送同一页。原参与入库的宇通年报另用于重建最新年度合并收入。海天味业（603288.SH）在下一包冻结前选定为新公司的整体验证样本，仅在既有全市场证券清单中出现。

宇通原回执中已有带来源的单条跟踪指标和问题。按各自所属章节重新交给同一个验证器，保留合格单条后由 14 项升到 16 项。只为经营情景另发的真实开发请求超时；这次无可用回执，保留当时财务与情景两项开放。[定点记录](../../tmp/usable-model-output-353/round2/yutong-scenarios/verified.json)

恒立与宇通的两次首答都在 10,240 输出预算下截断，宇通两次均无可见正文。新版对标准研究中使用自动或高推理的真实网关基础请求，将冷启动合计预留调为 20,480；已观察到的端点硬上限、用户设置的总预算、上下文容量和关闭推理时的预留继续生效。研究规划和实际派发使用同一函数，此数是每次请求上限，不是实际用量。[预算与路由测试](../../tmp/usable-model-output-353/round3/model-contracts.log)

按各任务首次落盘的已接纳研究节点计时，万华三次启动分别为无、33.90 秒、42.29 秒。恒立为 384.45 秒，宇通为 464.67 秒；这两个桌面时间均含资料收集。五次均留下阶段稿。逐任务记录同时保留已知回执的输入与输出 token 汇总，以及有多少次回执实际报告了该指标，费用未核对。[逐任务耗用](../../tmp/usable-model-output-353/round3/live-efficiency.json)

复查宇通的报告还发现，最新季度只列了资产负债项目。2026 三季报第 7 页和第 9 页分别印有两列完整的“前三季度（1–9 月）”标题，PDF 文本层把两个表头拼成了一个词。现在只在两侧各自构成完整期间、且原页逐个字符的位置可以对应时拆列。正式财务入口重建的 2026 年 1—9 月合并营业收入为 25,815,871,584.91 元、净利润为 3,207,993,641.99 元、经营活动现金流量净额为 8,004,418,053.31 元。三者均进入最新中期指标，保留累计期间与来源页。年报第 53 页也已经目视核对。[三季报财务复建](../../tmp/usable-model-output-353/round3/yutong-interim/replay.json) · [年报原页](../../tmp/usable-model-output-353/round3/yutong-annual-53.png)

原宇通 Markdown 在公司名及阶段状态之前显示了四节研究结论。现在标准报告先显示公司和报告状态，再显示重点财务变化及判断，各输出复用同一章节顺序。[阅读与列头回归](../../tmp/usable-model-output-353/round3/reading-and-layout.log)

## 海天味业测试所用便携包

2026-12-06 12:57（上海）构建，Windows x64，未签名测试包，43,319,472 字节。ZIP 的 SHA-256 为 `3BC902E6ACEB8FA540337E705FDD323B688E4A9DDF466646DD2F50D8CC46DCC1`。冻结的 22,937 项输入清单 SHA-256 为 `5811882bdf1e9484c1e059ed02e56a3c169621575089ce487eb98d9d1ca90b9e`。三次独立冷启动和包内 PDF 检查通过。包内 Rust 网关的 7 个回环集成用例通过。海天味业于 13:00:03 经桌面点击一次开始研究，测试使用当前 Windows 登录及隔离研究目录，沿用已授权模型配置。[海天测试包存档](../../tmp/usable-model-output-353/round3/haitian.zip) · [该包输入清单](../../tmp/usable-model-output-353/round3/haitian-inputs.jsonl.gz) · [绑定记录](../../tmp/usable-model-output-353/round3/artifact-binding.log) · [构建日志](../../tmp/usable-model-output-353/round3/release-package.log) · [真实 GUI 提交](../../tmp/usable-model-output-353/round3/heldout-gui.launch.json)

年报金额仅在原页可见表格竖线穿过该词、并落在两个实际字符之间时才能拆列，左右都须完整解析为金额。无竖线或位置有歧义的词不予拆分。宇通年报实际值逐分核对专项两项通过，另有 66 项财务与列头回归和 21 个子用例通过。[年报专项](../../tmp/usable-model-output-353/round3/annual-final.log) · [财务回归](../../tmp/usable-model-output-353/round3/core-financial.log) · [网关](../../tmp/usable-model-output-353/round3/package-gateway.log)

海天首次桌面任务运行 154 秒，查到 12 条公告目录，实际保存的 PDF 为零，模型派发为零。终态是等待输入，只能导出诊断。第二次启动使用独立数据目录，工作进程中断，经界面恢复后仍为等待输入，原件和模型派发各为零。两次都未生成普通报告。该包用宇通原件走正式财务路径另验了 8 个金额，全部逐分相符。[首次报告状态](../../tmp/usable-model-output-353/round3/heldout-result/report-check.json) · [首次账本](../../tmp/usable-model-output-353/round3/heldout-result/audit.json) · [恢复后账本](../../tmp/usable-model-output-353/round3/second-start/heldout-result/audit.json) · [真实原件 8 项核对](../../tmp/usable-model-output-353/round3/yutong-independent-result/summary.json)

## 下载失败后的修复与再次实测

候选包冻结前选定泸州老窖（000568.SZ）作为新公司，从空研究目录通过桌面开始。本轮沿用当前用户已经授权的模型，自适应预算由产品管理。海天测试揭示了三个需要分开处理的问题：实际 HTTP 请求数与恢复预算不符、慢速下载期间的进度与取消，以及零份原件时的诊断归因。新包及其实际结果在此独立记账。

本轮 ZIP 共 43,320,754 字节，SHA-256 为 `5172E5BC638F9D6989209A88B8ECE2E72C6EED5B813F7DE6EC144618F9256C2A`。冻结清单包含 22,937 项，SHA-256 为 `ed5108c0305245090231f60c065c7e4eb961d0dfe6c8d2332fdac3370c928f7e`。此前一次构建的首次冷启动在拉起侧车前发生 WebView2 访问异常，转储将异常地址定位在本机 `RTSSHooks64.dll`。保留原桌面配置重新构建，最终包三次冷启动均通过，包内 PDF 工作进程、历史稿读回、隐私与校验文件检查通过。[泸州老窖测试包存档](../../tmp/usable-model-output-353/round4/luzhou.zip) · [该包输入清单](../../tmp/usable-model-output-353/round4/luzhou-inputs.jsonl.gz) · [最终构建](../../tmp/usable-model-output-353/round4/release-package.log) · [绑定](../../tmp/usable-model-output-353/round4/artifact-binding.log) · [初次冷启动异常](../../tmp/usable-model-output-353/round4/first-build-crash.json)

官方请求先预留一次调用，每次实际发出请求（含重定向）时检查剩余预算、按需追加预留。慢速下载可以按已到达的数据检查取消、续租和清理临时文件；默认连接/读取超时调至 45 秒。下载失败与熔断产生对应的外部恢复动作，真正的已拒绝事实、币种冲突及原件完整性错误继续优先处理。下载及取消专项 54 项和 5 个子用例通过，恢复及记账专项 47 项和 6 个子用例通过，故障分类文件 7 项通过。[下载专项](../../tmp/usable-model-output-353/round4/download-final.log) · [记账专项](../../tmp/usable-model-output-353/round4/accounting-regression.log) · [诊断核查](../../tmp/usable-model-output-353/round4/diagnosis-final.log)

最终包在原有 Windows 用户下清除启动覆盖，关于页显示 3.5.3，随包侧车正常。包内 Rust 网关回环 7/7；招商银行和万华历史报告重开，招商银行两种语言各自哈希一致，万华取消稿只有一处集中缺口。前端使用项目已有的 Node 26 测试存储参数运行，26 个文件、374 项通过，1 项跳过。[关于页](../../tmp/usable-model-output-353/round4/default-version.json) · [网关](../../tmp/usable-model-output-353/round4/package-gateway.log) · [银行历史](../../tmp/usable-model-output-353/round4/bank-history-result.json) · [取消稿](../../tmp/usable-model-output-353/round4/cancelled.log) · [桌面回归](../../tmp/usable-model-output-353/round4/frontend-with-storage.log)

泸州老窖（000568.SZ）从空研究目录一次启动，12 份官方原件哈希均匹配。财务和经营首答分别返回 6,976 和 4,780 字节正文。10 次派发均收到回执，最终综合回答覆盖 18/18 项。任务仍为阶段稿，增长机会与预测两个必需阶段未通过，综合候选中的事实未形成经独立核查的声明。桌面两次导出之间正常退出、重新打开同一任务，两份 HTML 逐字节相同。包内使用已有原件复核美的、格力、立讯 92/92 个财务点及海康 7/7 个核查值。[实际导出](../../tmp/usable-model-output-353/round4/heldout-result/report.html) · [覆盖与状态](../../tmp/usable-model-output-353/round4/heldout-result/report-check.json) · [真实账本](../../tmp/usable-model-output-353/round4/heldout-result/audit.json) · [正常重开](../../tmp/usable-model-output-353/round4/heldout-result/gui.json) · [海康核查](../../tmp/usable-model-output-353/round4/hikvision-independent-result/summary.json)

## 综合稿的事实与必要职责

泸州老窖用于定位覆盖已满时的剩余阻塞。下一候选包冻结前选定研究未用过的晨光股份（603899.SH），继续从空研究目录通过标准桌面入口检验。人工双读和全新 Windows 用户的配置体验继续待验。

复查泸州老窖原页，2025 年报第 79、80、82 页分别支持收入、合并与归母净利润、经营现金流。原模型给摘要绑定了多页，旧阅读层只展示每段前两个引用。现在按原件与页码去重，保留全部不同的来源页。以同一历史任务重开，摘要重新显示了 80 和 82 页，投资逻辑可打开第 28 页，该页直接写有“双品牌、三品系、大单品”。[原件核查](../../tmp/usable-model-output-353/round4/source-review/report.md) · [年报第 28 页](../../tmp/usable-model-output-353/round5/luzhou-annual-28.png) · [重开后的页码](../../tmp/usable-model-output-353/round5/reopened-luzhou/page-links.json)

综合候选中带有“来源原句”标签。新逻辑只在余下文本整句匹配所引原件时去掉展示标签，并由既有主体验证、原句检验和金额校验重新判定。原泸州回执的分红预案整句通过，另三条未因局部重合获准。该项离线复核取得 1 条已验声明、0 条未支持事实，保留 18 项覆盖。历史任务原先的阶段状态仍按初次记录。首次综合同时要求模型提供关键判断所依赖的一条完整历史观测；问题已覆盖但仍无可核查事实时，允许在现有预算内只补一次事实声明，验证成功才合并。[同一回执复核](../../tmp/usable-model-output-353/round5/luzhou-recheck/verification.json) · [专项测试](../../tmp/usable-model-output-353/round5/report-and-graph.log)

2026-12-07 继续复核，已把普通稿在“18 项问题都已覆盖、仍有必需阶段或事实未通过”的提醒改为说明待核验原因。泸州同一任务在新版源码上重开保留阶段状态。3 个旧测试样本也已更新：批量来源样本带完整来源身份，坏章节样本实际提供待投影的章节，三语言空报告检查一次集中缺口。断言、报告投影、文本恢复等 104 项通过，报告和研究图交叉检查 77 项通过。[报告状态与引文](../../tmp/usable-model-output-353/round5/reopened-luzhou/report.md) · [104 项回归](../../tmp/usable-model-output-353/round5/assertions-and-recovery-final.log) · [77 项回归](../../tmp/usable-model-output-353/round5/report-and-graph-final.log)

## 晨光股份桌面测试与空队列退出修复

晨光股份使用的便携包为 43,326,299 字节，SHA-256 为 `18F54135C1F6115CEE1286D7D955B99672D2230762838D4A3D2812AD0304D3AA`。22,937 项构建输入的最终清单 SHA-256 为 `12bf985dd7d5f55cb603dd574bd901480d5dd99f5b08fc35df67fa7c69577245`。包内 Rust 网关 7 项通过，原 Windows 用户清除启动覆盖后，随包侧车就绪，关于页显示 3.5.3。[测试包存档](../../tmp/usable-model-output-353/round5/chenguang.zip) · [输入清单](../../tmp/usable-model-output-353/round5/chenguang-inputs.jsonl.gz) · [构建绑定](../../tmp/usable-model-output-353/round5/artifact-binding.log) · [关于页](../../tmp/usable-model-output-353/round5/default-version.json)

第一次搜索暂时只得到待核实的代码，界面禁用该候选；此次退出时未创建研究任务。再次打开同一测试目录，官方公司身份核实后，于上海时间 10:15:23 点击“开始研究”。任务入队，但此前空队列退出留下的暂停标志拦住了调度。通过桌面点击“继续队列”后，原任务开始执行，取得 12 份 PDF。该次测试有一次提交和一次人工恢复，按实际操作单列。[首次搜索](../../tmp/usable-model-output-353/round5/first-unverified-search.json) · [研究提交](../../tmp/usable-model-output-353/round5/heldout-gui.launch.json) · [原任务时间线](../../tmp/usable-model-output-353/round5/heldout-timeline.jsonl)

后续候选包在冻结前选定海澜之家（600398.SH）独立检验。启动恢复现在区分显式暂停和退出产生的暂停。空队列恢复可接收新的研究；有待处理任务或在途所有者时仍保留暂停。以现有数据库启动、首个任务执行、FIFO 顺序、中断恢复及退出排空等 46 项测试通过。留出测试在同一空研究目录先正常退出再双击打开，检查一次提交能否直接运行。[队列回归](../../tmp/usable-model-output-353/round6/queue-regression.log)

晨光原任务在 734.49 秒后进入等待输入。8 次模型请求均收到回执；覆盖 17/18，研究方法段仍待核验。综合稿有 1 项已验事实、0 项未获支持的事实。原窗口导出了 55,719 字节 HTML，正常退出重开同一报告后再次导出，两份内容相同。核看 2026 年三季报原页，营业收入同比 +3.9%、合并净利润 +1.7%、经营现金流净额 −17.9% 分别对应第 10、11、13 页，比较期间均为前三季度。[普通稿](../../tmp/usable-model-output-353/round5/heldout-result/report.html) · [状态](../../tmp/usable-model-output-353/round5/heldout-result/report-check.json) · [账本](../../tmp/usable-model-output-353/round5/heldout-result/audit.json) · [桌面重开](../../tmp/usable-model-output-353/round5/heldout-result/gui.json) · [引文原页索引](../../tmp/usable-model-output-353/round5/source-review/links.json)

晨光财务、经营与反方的首轮输出预算均为 20,480，分别返回 12,984、12,591 和 11,228 字节正文。综合首轮仍为 10,240，以 length 结束，只留下 523 字节。新版将同类思考档位的调整延伸到综合阶段，继续执行用户和端点上限。财务问题示例改用同页同期间的一条真实观测，比较期单列。对于未能验证的方法段，若综合稿已有可展示、数值校验通过且能定位原页的财务观测，恢复路径可以据此写明实际执行的核验，再交给原验收器。晨光原综合回执离线重验从 17/18 到 18/18，综合校验通过，未再请求模型。该结果仅针对综合阶段，保留原任务的阶段稿记录。[综合回执重验](../../tmp/usable-model-output-353/round6/chenguang-recheck/verification.json) · [综合与增长回归](../../tmp/usable-model-output-353/round6/combined-model-regression.log)

## 增长机会清单的保存与重验

增长机会的首轮示例与补问现共用同一结构。每项记录标题、增长机制和各自的证据。材料不足以估计概率与期限时保留未知。收到只有摘要的回答时沿用既有单字段补问和预算；验证器区分可读叙述与实际获准的机会项。旧命名数组中保留的引用仍按原页独立验证。

中间包 SHA-256 为 `B1C4B0EA9F9371FA8D22142E199F5BD11111FA2C0640D65590CAAB81485224C9`，三次冷启动通过。固定回执回归发现二次提取职责内容时丢掉了原本有效的 `opportunities` 数组，三家公司因此均回退成阶段稿。中间包未提交新的留出研究。修复后再次核对职责内的机会清单，同时检查其他职责不会继承这组数据。研究图与前后代手工与自动验证模式的 96 项回归通过。[中间包](../../tmp/usable-model-output-353/round6/growth-regression.zip) · [构建输入](../../tmp/usable-model-output-353/round6/growth-regression-inputs.jsonl.gz) · [回归日志](../../tmp/usable-model-output-353/round6/graph-regression-final.log)

## 海澜之家测试包

Windows x64 未签名便携包为 43,334,603 字节，SHA-256 为 `120DB25536D1801A7CD39A3EB8807101789E05B2828BC0A9973B75AB0FE22777`。构建基线为 `c2fc628bde0ad5f3afced544400e99059a55a9b3`，22,937 项输入的最终清单 SHA-256 为 `4932e73bfeae8ccd947fba21f0e26e186ae4c5bd3c65e65429d9153b854a9554`。三次冷启动、包内 Rust 网关 7 项和受影响路径的 81 项测试通过。清除启动覆盖后，当前 Windows 用户的关于页显示 3.5.3，随包侧车就绪。[测试包存档](../../tmp/usable-model-output-353/round7/hailan-supor.zip) · [该包输入清单](../../tmp/usable-model-output-353/round7/hailan-supor-inputs.jsonl.gz) · [构建绑定](../../tmp/usable-model-output-353/round7/artifact-binding.log) · [专项回归](../../tmp/usable-model-output-353/round7/affected-regression.log) · [关于页](../../tmp/usable-model-output-353/round7/default-version.json)

三个固定样本均在 4 次调用内完成。中芯国际与比亚迪各有 16 项已答和 2 项有据限制，茅台 18 项已答，均无开放项或未支持事实。针对同一便携包，沿正式财务入口复核美的 32 项、格力 32 项、立讯 28 项及海康 7 项，全部符合既有原件。[固定样本](../../tmp/usable-model-output-353/round7/fixed-owners.log) · [美的](../../tmp/usable-model-output-353/round7/package-midea.log) · [格力](../../tmp/usable-model-output-353/round7/package-gree.log) · [立讯](../../tmp/usable-model-output-353/round7/package-luxshare.log) · [海康](../../tmp/usable-model-output-353/round7/package-hikvision.log)

留出研究目录先在桌面正常退出。第一次重开后，导航过程中 WebView 进程发生访问冲突，转储中的故障模块为 `RTSSHooks64.dll`；当时任务、模型派发均为零。关闭失去浏览器界面的隔离测试进程后，用同一个目录和相同的包再次打开。上海时间 15:06:05 点击“开始研究”，任务直接进入运行，未点击“继续队列”。[首次正常退出](../../tmp/usable-model-output-353/round7/heldout-gui.empty-exit.json) · [桌面提交](../../tmp/usable-model-output-353/round7/heldout-gui.launch.json) · [研究时间线](../../tmp/usable-model-output-353/round7/heldout-timeline.jsonl)

海澜之家原任务耗时 1,704.79 秒。9 次模型派发均收到回执，综合稿有 34 条已验声明、0 条未获支持的事实，所有必需模型阶段均有保留内容。12 条公告目录中取得 10 份原件。缺少 2021、2022 年报，历史财务义务保持开放，整份报告为 17/18、waiting_input。正常重开的普通 HTML 与首份导出相同。为检验同一冻结包能否在官方原件齐备时自然完成，下一家公司预先选定苏泊尔（002032.SZ），沿用同一 ZIP、模型配置及默认标准研究，使用独立研究目录。[海澜普通稿](../../tmp/usable-model-output-353/round7/heldout-result/report.html) · [终态与缺口](../../tmp/usable-model-output-353/round7/heldout-result/report-check.json) · [请求账本](../../tmp/usable-model-output-353/round7/heldout-result/audit.json) · [双次导出](../../tmp/usable-model-output-353/round7/heldout-result/gui.json)


## 苏泊尔一次生成完整报告

苏泊尔使用与海澜之家相同的已冻结便携包。在空研究目录中于上海时间 15:36:43 提交一次，15:46:01 写入完整稿。12 份公告原件均已取得，6 次模型请求均收到回执，18 项已回答，38 条声明通过自动验证，0 条未支持事实。桌面导出成功，第一次重开时 WebView 崩溃；单独重开同一记录后，第二份导出与首份逐字节一致。使用该 ZIP 的两家留出企业中，一家达到完整交付。[完整 HTML](../../tmp/usable-model-output-353/round8/heldout-result/report.html) · [任务终态](../../tmp/usable-model-output-353/round8/heldout-result/report-check.json) · [请求账本](../../tmp/usable-model-output-353/round8/heldout-result/audit.json) · [重开导出](../../tmp/usable-model-output-353/round8/heldout-result/gui-after-retry.json) · [核读](../../tmp/usable-model-output-353/round8/source-review/reader-check.md)

下一次冻结包在测试前选定老板电器（002508.SZ）。当前修改针对两类在原件复核中发现的问题：下载截断后的补取，以及报告对证据缺口和经营现金流原因表述过宽。新样本沿用空研究目录、真实模型和标准桌面入口。


## 官方原件补取与报告表述范围

海澜之家原任务中的两份年报首次下载分别花了 221 秒、293 秒后失败。修复阶段仅记录最终错误 `FILING_CONTENT_UNSAFE`，缺少两次响应的原始字节，具体失败原因无法还原。保存在独立目录的随后探测从同一官方地址取得了两份完整年报，耗时 7.86 秒和 4.31 秒。新代码将“已收到 PDF 头，传输结束时缺少 EOF”交回现有暂态恢复流程，15 秒退避与调用、时间和次数限制沿用同一任务账本。非 PDF、超限和校验失败的原件继续拒收。下载过程中按到达的数据检查取消和租约。[单独补取记录](../../tmp/usable-model-output-353/round7/missing-originals-independent/result.json) · [保存原件](../../src/openthesis/download_safety.py) · [错误映射](../../src/openthesis/market_data.py) · [受限恢复](../../src/openthesis/financial_sources/recovery.py)

新的财务证据检查识别已有正式合并余额却被笼统称作缺失，以及将资本开支直接归因为经营现金流变动的表述。报告按独立句重新验证，保留通过的正文。海澜之家原回执中，执行摘要和投资逻辑各有一处触发规则，保留 34 条已验声明，历史数据缺口仍为开放。苏泊尔同一综合回执重验保留 18 项已答、38 条已验声明。研究指令现要求区分报表科目金额和驱动因素各自对变动的贡献。苏泊尔首次重开 WebView 的转储记录了 `RTSSHooks64.dll` 访问冲突。[海澜重验](../../tmp/usable-model-output-353/round9/round7-recheck/scope.json) · [苏泊尔重验](../../tmp/usable-model-output-353/round9/round8-recheck/scope.json) · [重开转储摘要](../../tmp/usable-model-output-353/round8/first-reopen-crash.json) · [实际构建输入差异](../../tmp/usable-model-output-353/round9/changes-since-r7.json)


## 老板电器留出研究

测试包 SHA-256 为 `A3A9612C0522D56B44159E0B78F7093B3FC56A8BD0C38AE942D4E89983DC3F5A`，43,338,612 字节。22,938 项输入清单 SHA-256 为 `d0ffa3f3141c6697882b11e4e6071879bc5788185fece446b25e82d808d6e419`。三次冷启动、随包 Rust 网关 7 项通过。现有 Windows 用户以无覆盖的普通方式启动，相应侧车就绪，关于页显示 3.5.3。[测试包存档](../../tmp/usable-model-output-353/round9/robam.zip) · [该包输入清单](../../tmp/usable-model-output-353/round9/robam-inputs.jsonl.gz) · [构建绑定](../../tmp/usable-model-output-353/round9/artifact-binding.log) · [关于页](../../tmp/usable-model-output-353/round9/default-clean-launch.json)

上海时间 16:13:24 通过桌面开始老板电器的默认标准研究，约 10 分 31 秒后写出阶段稿。12 份原件到齐，5 次派发均收到回执，17 条声明核验、0 条未支持事实。17/18 项已回答，2025 年度已验财务期间缺失。财务首轮 JSON 的同一职责内出现两个 claims 键；另一职责的内容也未进入阶段稿。反方补问产出了文字，缺少目标要求的有效引文绑定。用户路径显示阶段性研究，两次桌面普通导出相同。原任务终态为 waiting_input。[原稿](../../tmp/usable-model-output-353/round9/heldout-result/report.html) · [任务缺口](../../tmp/usable-model-output-353/round9/heldout-result/report-check.json) · [请求账本](../../tmp/usable-model-output-353/round9/heldout-result/audit.json) · [导出与重开](../../tmp/usable-model-output-353/round9/heldout-result/gui.json)

新包留出研究在测试前选定公牛集团（603195.SH），使用同样的桌面入口、空目录及已授权模型。老板电器的原回执和原件另作回归。


## 2026-12-08 原件与回执复验

老板电器财务首轮回执的重复键位于 `assigned_role_outputs.financial-analyst.claims`，两个同名数组的长度分别为 10 和 5。新逻辑保留原回执，隔离有歧义的整个职责，独立解码并验证其他职责。拒绝、重复外层职责名及非有限数值继续阻止这条恢复路径。用原请求的来源别名重新检查，会计风险职责恢复 5 条通过核验的声明，状态为部分完成，财务分析可单独请求 `financial_quality`。此次回执复核模型派发为零。[真实回执重验](../../tmp/usable-model-output-353/round10/robam-receipt.json)

海澜之家两份旧年报进入隔离重建后，在 2022 年报的合并利润表第 107 页读到了本期和 2021 比较期营业总收入。进一步核对 2021 年报直采结果发现，原 PDF 将两个印刷页并排排版，中文和西文字体字框高度不同。旧读取器把第 55 页少数股东权益 102,046,572.07 元配到归母权益，把第 60 页投资支付的现金 3,294,382,089.99 元配到购建长期资产支出。新读取器用连续页码和重复刊名区分左右印刷页，按源字形的文字矩阵基线归行，保留真实 PDF 页和坐标。从同一原件重取后，归母权益为 14,986,745,716.79 元，购建长期资产支出为 510,672,209.73 元，经营现金流净额为 4,361,248,948.46 元。解析版本升为 v37，以便新研究重验旧缓存。[权益原页](../../tmp/usable-model-output-353/round9/hailan-independent-result/2021-page-55.png) · [现金流原页](../../tmp/usable-model-output-353/round9/hailan-independent-result/2021-page-60.png) · [修复后可定位金额](../../tmp/usable-model-output-353/round10/hailan-spread.json) · [含 4 份真实 PDF 的 45 项版面和原件回归](../../tmp/usable-model-output-353/round10/originals-and-layout.log)

模型、现金流证据、来源获取与恢复等交叉回归 179 项通过（另 14 个子用例）。独立运行旧通用协议 `test_text_output_recovery.py` 时，11 项断言仍失败。用老板电器冻结包内的旧模块对相同测试复跑，得到同样的 11 个失败 ID，涉及旧协议整轮重写和上下文限额预期。保留这组负结果。[交叉回归](../../tmp/usable-model-output-353/round10/current-regression.log) · [现有用例](../../tmp/usable-model-output-353/round10/model-and-rows.log) · [上一包同环境基线](../../tmp/usable-model-output-353/round10/legacy-r9-baseline.log)

用三家冻结的固定回执生成三组匿名对照稿，每家各一对，供两名读者分别记录原页和评分。中芯国际、比亚迪、贵州茅台每次各 4 个生成请求。只统计模拟请求输入字节，各公司从 3.5.2 的 287,820、255,736、333,236 变为 104,085、114,515、153,257。各包的资格门槛、输出预算与恢复策略也有差异。这些回放没有供应商 token 或费用，真实同题三对及双人评分仍待验。[匿名读稿包](../../tmp/usable-model-output-353/round10/paired/三公司读稿材料.zip) · [开发侧核对表](../../tmp/usable-model-output-353/round10/paired/developer-key.json) · [调用与覆盖](../../tmp/usable-model-output-353/round10/fixed-owners.log)


老板电器 2025 年报的六项核心财务数据从原 PDF 的新缓存全部通过。资产第 56 页、归母权益和负债第 57 页、收入第 60 页、净利润第 61 页、经营现金流第 64 页。报告列明单位为元；程序以公司身份、同份原件中的标准无保留审计意见和明确的准则编制陈述验证列报依据。对美元列报、保留及否定意见的测试仍然阻止该路径。[从原件重建的明细](../../tmp/usable-model-output-353/round10/robam-check/fresh-rebuild-summary.json)

## 公牛集团测试包与表格单位复核

测试包为 43,345,175 字节，SHA-256 为 `9429ABE44590267D1455C25E9C407BE18EBB346DFE4CD1754F94BF277D3814FB`。三次冷启动通过，包内 Rust 网关 7 项通过，无启动覆盖时关于页显示 3.5.3。[公牛测试包](../../tmp/usable-model-output-353/round10/gongniu.zip) · [输入清单](../../tmp/usable-model-output-353/round10/gongniu-inputs.jsonl.gz) · [构建绑定](../../tmp/usable-model-output-353/round10/artifact-binding.log) · [关于页](../../tmp/usable-model-output-353/round10/default-version.json)

包内财务重建确认海澜年报原行已纠正，但右半页沿用同表左半页的“单位：元 币种：人民币”时，两项正确金额仍被隔离。新修复仅在明确识别的对开版面中、同一具名报表及主体、比较年度及表头完全一致时，关联已经读取的原始单位说明，同时保留原 PDF 页码和币种。下一候选包在运行前选定伊利股份（600887.SH）另测真实桌面标准研究。公牛集团结果按其原始包独立记录。[包内原终态](../../tmp/usable-model-output-353/round10/hailan-independent-result/summary.json) · [单位证据复核](../../tmp/usable-model-output-353/round11/unit-trace.log)

公牛集团 12:49:21 经桌面提交一次，13:01:22 写出阶段稿。12 份披露均已保存，6 次模型派发中 5 次收到回执，反方请求的远端结果未知。17 条声明通过，0 条未支持事实。18 项义务中 16 项已答，资产负债表稳健性及估值敏感性缺少可核验的实质分析。开发者核对三季报第 8、9、11 页，报告突出展示的收入同比增长 0.1%、合并净利润下降 4.9%、经营现金流净额下降 38.8%，均为 1—9 月累计口径。首次普通 HTML 导出和退出成功，两次重开窗口未能显示报告，首次崩溃转储定位到本机 RTSSHooks64.dll。稍后从同一研究历史正常重开，导出内容逐字节一致。[阶段稿](../../tmp/usable-model-output-353/round10/heldout-result/report.html) · [覆盖](../../tmp/usable-model-output-353/round10/heldout-result/report-check.json) · [账本](../../tmp/usable-model-output-353/round10/heldout-result/audit.json) · [原页](../../tmp/usable-model-output-353/round10/source-review/links.json) · [首次重开](../../tmp/usable-model-output-353/round10/first-reopen-crash.json) · [最终只读重开](../../tmp/usable-model-output-353/round10/heldout-result/gui-after-retry.json)

老板电器进一步在原任务副本上复核了最终研究义务。按原定 2021—2025 年计划重新计算，历史财务表现从缺少 2025 年变为已回答，原任务报告及其他来源的 100 条事实保持原有记录。[历史财务义务复算](../../tmp/usable-model-output-353/round10/robam-check/isolated-history-obligation-result.json)

## 12 月 8 日伊利股份候选包

Windows x64 便携包共 43,345,416 字节，SHA-256 为 `7EBB884AAB9E90C56188CB3041EB4A9ADF373FAEC53A6286DA339D369F4AD6E3`。22,938 项构建输入的清单 SHA-256 为 `f862e475a59dfd2f2608cf1624b955df402ff16b20a8f5e255f61ca74d9ae16c`。三次独立冷启动通过。在当前 Windows 帐户直接启动、无覆盖配置时，侧车就绪，关于页显示 3.5.3。[伊利测试包存档](../../tmp/usable-model-output-353/round11/yili.zip) · [当时的校验文件](../../tmp/usable-model-output-353/round11/yili.zip.sha256) · [构建绑定](../../tmp/usable-model-output-353/round11/artifact-binding.log) · [默认桌面启动](../../tmp/usable-model-output-353/round11/default-version.json)

财务解析版本 v38。以包内侧车从海澜之家披露原件重建，2021 年四个金额均已进入通过验证的研究事实，模型派发为零。第 55 页归母权益为 14,986,745,716.79 元，第 57 页营业收入为 20,188,035,567.08 元，第 60 页经营现金流净额为 4,361,248,948.46 元，购建长期资产支出为 510,672,209.73 元。四项均保留原行和页码。[包内正式入库结果](../../tmp/usable-model-output-353/round11/hailan-independent-result/summary.json) · [46 项版面及币种专项](../../tmp/usable-model-output-353/round11/spread-and-currency.log)

扩展财务边界回归 102 项中通过 98 项。现存四项失败涉及损坏 PDF 的后备诊断、模拟文本窗口失败后的保留页数、第一季度英语相对列标题的比较期推断、英文无名归母权益小计。上一冻结包模块在同一环境也复现这四个失败。首两项测试与当前实际读取路径有出入，后两项分别存在比较期误判及漏取金额的风险。[当前结果](../../tmp/usable-model-output-353/round11/financial-boundaries.log) · [旧包对照](../../tmp/usable-model-output-353/round11/frozen-r9-financial.log)

伊利股份于 19:59:13 经桌面点击一次，12 份披露原件全部到齐，18 项义务均已回答，39 条声明通过，未支持事实为零。原始披露风险分析未通过核验，任务终态为等待输入。正常退出后从历史重开，前后两份 HTML 逐字节一致。首个尝试在研究提交前遇到本机 RTSSHooks64.dll 异常，第二次停在自动化选择市场，数据库在实际提交前有 0 项研究任务。[本次阶段稿](../../tmp/usable-model-output-353/round11/heldout-result/report.html) · [账本](../../tmp/usable-model-output-353/round11/heldout-result/audit.json) · [重开导出](../../tmp/usable-model-output-353/round11/heldout-result/gui.json)

## 中文完整日期与来源风险核验

伊利模型把总资产和负债正确写成“2026年9月30日”及原表金额。验证器识别 ISO 日期，曾把中文月、日误当成金额冲突。修复将完整报告日期和数值绑定到同一条原始证据，防止同年不同季度的值因金额相等而错配。原回执离线复验，伊利财务职责从 8 条已验声明和 1 个可读分析节点增为 12 条和 2 个，新增资产负债表分析，模型派发为零。同一修改下公牛财务职责仍保留 14 条原先已验声明。来源风险职责的提问现在要求分别给出原披露的完整原句、对哪个判断有影响及复查动作。下一冻结包在开始测试前选定中国巨石（600176.SH）从空研究目录作新的实测。[修复前](../../tmp/usable-model-output-353/round11/financial-receipt-before-date.json) · [修复后](../../tmp/usable-model-output-353/round12/financial-receipt-comparison.json) · [日期、断言和模型回归](../../tmp/usable-model-output-353/round12/date-and-claims.log)

中国巨石测试所用的 Windows x64 便携包为 43,345,024 字节，SHA-256 为 `D6B0F02EC78D119CB400E33C0186A755C1F4B561F743D30EEF1AC56D7687F2B1`。22,938 项构建输入的清单 SHA-256 为 `73622c04d9f17178a0ef531b66d06d224d2fe9495d8a0d3af3ca334d9e115047`。三次冷启动通过，包内 Rust 网关回环测试 7/7 通过。当前 Windows 帐户无覆盖启动时关于页正常显示 3.5.3。海澜 2021 年报四个原值再经该包侧车全部核验入库。使用包内编译模块重跑中芯、比亚迪、茅台的固定回执，每家 4 次模拟生成，18 项义务均已回答或有依据地受限；三家都没有开放项或未支持事实。这些用例不计入真实模型成功率。[中国巨石测试包存档](../../tmp/usable-model-output-353/round12/jushi.zip) · [SHA-256](../../tmp/usable-model-output-353/round12/jushi.zip.sha256) · [当时的输入清单](../../tmp/usable-model-output-353/round12/jushi-inputs.jsonl.gz) · [构建绑定](../../tmp/usable-model-output-353/round12/artifact-binding.log) · [关于页](../../tmp/usable-model-output-353/round12/default-version.json) · [海澜原页与值](../../tmp/usable-model-output-353/round12/hailan-independent-result/summary.json) · [固定回执](../../tmp/usable-model-output-353/round12/fixed-coverage.json) · [159 项模型及数值回归](../../tmp/usable-model-output-353/round12/prompt-and-values.log)

开发者复核伊利三季报第 7、8、9 页的收入、合并净利润和经营现金流，与普通报告中的前三季度收入增长 3.6%、净利润下降 17.1%、经营现金流净额增长 64.3% 相符。第 4 页的首次回购发生在 10 月 22 日，属于季度末之后的事项。[利润表](../../tmp/usable-model-output-353/round11/source-review/1225644500-e165e6ee19441a1c-p7.png) · [净利润原页](../../tmp/usable-model-output-353/round11/source-review/1225644500-e165e6ee19441a1c-p8.png) · [现金流量表](../../tmp/usable-model-output-353/round11/source-review/1225644500-e165e6ee19441a1c-p9.png)

复核伊利被拦下的来源风险职责时，7 个引用别名均能找到，但 3 条被标为数值事实的声明缺少必要字段。模型称年报未提供审计意见，2025 年报第 2 页实际列明标准无保留意见。三季报第 5–6 页披露应收、存货、应付和合同负债的比较余额；这些余额不足以单独证明对经营现金流变化的贡献。原阶段稿维持等待核验。[逐条核验与原页依据](../../tmp/usable-model-output-353/round12/source-risk-review.json)

## 中国巨石桌面单次提交结果

12 月 8 日 20:18:19 点击默认标准研究，20:33:42 进入等待输入。12 份原件到齐，8 次模型派发均收到回执，首次有据分析用时 408.90 秒，总计 922.96 秒。18 项问题已回答，29 条声明通过核验，未支持事实 0 条。反方首答和情景补问均因输出长度截断，来源风险职责保留了 3 个分析节点；独立情景预测职责没有可接纳的结果。综合稿已形成，整项研究仍是阶段稿。首次导出、正常退出和历史重开均成功，前后 HTML 逐字节一致。[报告](../../tmp/usable-model-output-353/round12/heldout-result/report.html) · [完成判定](../../tmp/usable-model-output-353/round12/heldout-result/report-check.json) · [逐请求与原件](../../tmp/usable-model-output-353/round12/heldout-result/audit.json) · [重开导出](../../tmp/usable-model-output-353/round12/heldout-result/gui.json)

开发侧核对三季报第 7、8、10 页，2026 年 1—9 月累计收入、合并净利润、经营现金流净额较上年同期分别增长 30.0%、105.3%、85.4%。第 10 页显示购建长期资产支出由 5.99 亿元增至 31.33 亿元，增量超过经营现金流的增量，支持报告用两者之差观察现金流的分析。对全年现金流及应收周转的判断仍属待跟踪事项。包内原件复算美的 32 点、格力 32 点、立讯 28 点、海康 7 点相符。双人读稿和全新 Windows 帐户验收待完成。[现金流原页](../../tmp/usable-model-output-353/round12/source-review/1225610207-73d0a2bbb40b1e4e-p10.png) · [各公司包内回归](../../tmp/usable-model-output-353/round12/packaged-exit-codes.json)

## 情景补问与现场测试交接

2026-12-09，Windows x64，Asia/Shanghai。用户指定由开发方修改代码和运行普通测试，真实软件测试由用户在场观察。本轮使用本地披露、历史回包和模拟响应，真实模型派发数为 0。

| 检查 | 本轮结果 |
|---|---|
| 中国巨石截断回包 | 对原任务数据库作只读回放。在 12,404 字节完全相同的回包中，三种情景均已闭合，其后的敏感性分析截断。旧包接纳 0 种，新代码保留悲观、基准、乐观三种。职责核验保留 23 项假设和 2 项分析假说，已核验事实为 0，仍为部分完成。该历史回放采用父请求的 66 个来源绑定与原件快照取交集，无法据此还原旧补问实际发送的每条材料。新补问的实际材料范围另有入口测试。[修复前](../../tmp/usable-model-output-353/round13/before.json) · [修复后](../../tmp/usable-model-output-353/round13/after.json) |
| 正常入口与请求大小 | 标准研究的反方分析只补情景时，携带可比期间、经营现金流、资本开支、原始反证及上游引用的旧数据。材料中缺少原件的引用不能为新结论作证。相同模拟输入和网关序列化下，首问 15,973 字节，旧补问 6,778 字节，新补问 6,326 字节。此处只计请求字节。[入口测试](../../tests/test_scenario_repair_packet_353.py) · [旧包测量](../../tmp/usable-model-output-353/round13/measurement-before.json) · [本包对应源码测量](../../tmp/usable-model-output-353/round13/measurement-after.json) |
| 已收回包的恢复 | 在本地写入研究结果时注入故障。重开后，同一个请求、目标与恢复计划能用已存回包完成验证，无新增派发。计划改变、回包缺失或远端状态未知仍受原有检查约束。模型输出、恢复和引用相关的 150 项用例通过。[故障用例](../../tests/test_text_field_recovery_edges.py) · [测试结果](../../tmp/usable-model-output-353/round13/final-model.log) |
| 财报原件与解析 | PDF 解析版本升为 v39，重新提取时旧候选缓存失效。修复第一季度英文模糊比较列、无名归母权益小计漏取，以及 PDF 子进程启动失败的诊断。模拟中间页窗失败后保留前 16 页。82 项版面、期间、页窗等用例和另 20 项财务用例均通过，后者使用了海澜之家 2021 年、万华化学 2024 与 2025 年、冰轮环境 2025 年本地年报。[版面与期间](../../tmp/usable-model-output-353/round13/final-financial-boundaries.log) · [财报与缓存](../../tmp/usable-model-output-353/round13/final-financial-originals.log) |
| 界面普通测试 | 模拟桌面接口，覆盖报告工作区、任务列表和会话状态，72 项通过。Vitest 使用 jsdom 的本地存储，启动测试进程时设定 `NODE_OPTIONS=--no-experimental-webstorage`。[前端单元测试](../../tmp/usable-model-output-353/round13/final-desktop-unit.log) |
| 包内研究逻辑 | 用本地 Python 读取最终 ZIP 的 PyInstaller 编译模块，在桌面及侧车均未启动的情况下重跑中国巨石原回包，结果与源码逐项一致。再在三个独立目录回放标准研究，每家公司 4 次模拟请求。中芯国际、比亚迪各回答 16 项、另 2 项有据受限，贵州茅台回答 18 项。三项任务均完成，开放问题和未支持事实均为 0。[包内模块检查](../../tmp/usable-model-output-353/round13/final-archive.log) · [中国巨石](../../tmp/usable-model-output-353/round13/packaged-replay.json) · [三家公司](../../tmp/usable-model-output-353/round13/packaged-fixed/fixed-coverage.json) |

本轮 Windows x64 未签名便携包为 43,358,701 字节，SHA-256 为 `CD44AE29394D99CB040FC0BA6A54EC8F835E3CFF029EF0B981E284C64509431D`。构建基线为 `c2fc628bde0ad5f3afced544400e99059a55a9b3`，构建输入包含工作区内的未提交变更。按 `scripts/generate-release-snapshot.py` 的规则，22,939 项输入含实际编入包中的两份版本元数据，清单 SHA-256 为 `5e983e98e9f7d374eddbe5a6d711c8aa75e6da4ef5c79e23e1847e22f7fefcbe`。使用 `package-desktop.ps1 -SignatureMode unsigned-test -DeferRuntimeChecks` 构建，ZIP 完整性、必需文件、版本元数据及包内隐私扫描通过。[便携包](../../installer-output/OpenThesis-3.5.3-windows-x64-portable.zip) · [校验文件](../../installer-output/OpenThesis-3.5.3-windows-x64-portable.zip.sha256) · [输入清单](usable-model-output-3.5.3-inputs.jsonl.gz) · [构建日志](../../tmp/usable-model-output-353/round13/release-package.log) · [构建绑定](../../tmp/usable-model-output-353/round13/final-binding.log)

现场验收待完成。以该哈希的便携包进行冷启动、包内 PDF 读取、从空任务单次提交标准研究、报告阅读与导出、正常退出后历史重开，最后由用户和另一位 QA 核对结论及原件。状态保持 Acceptance: PENDING · User Test: PENDING · Upload Ready: NO · Publication: PENDING。
