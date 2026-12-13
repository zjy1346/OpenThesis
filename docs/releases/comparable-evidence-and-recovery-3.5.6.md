# OpenThesis 3.5.6 · 比较资料与研究恢复

工作流 `comparable-evidence-and-recovery`。2026-12-13 用户明确回复「同意」，批准两组同版修复并交付便携包。Decision: APPROVED。Acceptance: PENDING · User Test: PENDING · Upload Ready: NO · Publication: PENDING。

## 目标与依据

一次标准研究应尽可能利用已核验的同期资料。用户能区分原报、当期披露的比较列与尚未证实的可比口径。遇到无效模型输出或进程中断时，保留可复用的进度和证据，控制重复调用。

[3.5.5 独立检查](../qa/independent/Codex-3.5.5-2026-12-12/CodexQA-3.5.5-Independent-2026-12-12.md)确认紫金旧库补表及两条未知请求保留。海螺历史稿仍称同期资本支出缺失，但所引原件第 14 页存在比较列。另有输出恢复 17 项、覆盖检查点 2 项、架构契约 4 项历史失败。[上版记录](research-upgrade-and-report-3.5.5.md)与[3.5.4 QA](../qa/3.5.4qa.md)记录了真实样本边界和既有回归。未证明全部失败都是线上缺陷。

## 决策核对

只读核对 3.5.4 的五份原始请求、3.5.5 包内回放的 `prompt-2.json` 和 `pdf-checked/interim.json`。财务分析请求包含本期 4,859,594,177 元，未包含上年同期比较列 6,439,299,127 元或另一期原报 6,465,739,959 元。财务汇总把两者并列为未解决差异，章节里缺乏说明。2025 全年 9,636,323,135 元在综合请求里可见，不能把财务分析请求的材料边界当成披露缺失。年度、累计期间和两份来源应分别处理。

17 项输出恢复用例都经过同一处拦截。旧协议单项请求的测试要求有预算且可安全重试时只补一次。结构化研究已有明确禁止在未知边界重新生成整包的回归。综合、材料覆盖和断言核验也可能没有字段契约，不能仅凭缺少契约开放重发。只为明确限定的单项任务保留一次协议补偿，验证原始应答留存、并发去重、取消、代次校验、已付费结果重验和最终业务核验。未知结果不得重发。

两项检查点用例把 18 项研究义务当成固定分片数。该样本按容量产生 17 批，需分别验证分片完整性和研究义务。四项架构用例涉及公开恢复入口先入队再由后台执行、测试替身和路径示例被当成真实机器访问、应用外壳直接调用桌面适配层。拟保留持久队列，核验后台执行路径，将窗口和任务协调交给应用钩子，并分别检查生产代码边界和测试隔离。

## 已批准范围和验收

| 范围 | 决策、涉及模块及可观察结果 |
|---|---|
| 同期数据与报告 | 沿 `financial_comparatives.py`、`financials.py`、`research_execution/base_questions.py` 和 `report_document.py` 核查从原始证据到实际请求、普通稿和技术稿的路径。海螺 2026 年三季报第 14 页本期 4,859,594,177 元、上年同期比较列 6,439,299,127 元各有依据。存在原报差异时分列提示，不依据单一行推导总体资本配置、自由现金流或未经证明的重述同比。历史原话与当前可用事实区分，原件未入库时不制造数据。验证重开、导出、缺失来源与异口径反例。 |
| 输出恢复与检查点 | 对照 `research_execution/`、`research.py`、`test_text_output_recovery*.py` 及 `test_coverage_checkpoint_identity.py` 定位 19 项失败。保持已有预算、证据核验、取消、并发和未知请求约束。可修复的失败在既有策略内处理，已收到的结果可重验，旧检查点不得跨输入复用。 |
| 架构及回归 | 对照 `test_architecture_contract.py` 核对 `service.py` 和 `desktop/src/` 的恢复入口、界面职责及桌面传输边界。优先修实际问题，确实过期的测试以现行等价或更强断言替代，禁止删测、跳过、弱化契约或提高付费预算。逐项复跑全部 23 项及相邻路径。 |
| 交付 | 复测旧库升级、三章正文、置信度、财务指标和一次 18 项离线研究。同步版本，运行 Python、前端和 Rust 测试，生成 Windows x64 便携测试包、输入清单和 SHA-256，复核包内代码。 |

## 边界及未决事项

同版处理以上各项并交付便携包，范围已确认。仅用隔离数据和本地离线回放，不操作用户现场任务或重发未知请求。真实软件、真实模型与界面验收由用户在场观察。没有启动独立 QA 或 GitHub 上传的安排。

## 开发范围核对

| 项目 | 影响 | 核对方式 |
|---|---|---|
| 生产行为 | YES | 比较资料筛选、报告证据说明、限定单章补偿与桌面关闭协调 |
| 依赖 | NO | Python、npm、Cargo 依赖不变。仅同步应用自身版本号 |
| 构建配置与成品 | YES | 版本资源和锁文件、Windows x64 未签名测试包 |
| 用户工作流 | YES | 标准研究、旧稿重开与导出、任务窗口和恢复路径 |
| 仅验收元数据 | NO | 存在生产源码变更 |
| 路径 | STANDARD | 候选包需绑定输入清单、构建信息与 SHA-256 |

## 实现与测试依据

- `financial_comparatives.py` 按同一公司、币种、合并口径、精确期间和公告身份区分比较列、历史原报及全年值。`research_execution/base_questions.py` 核对原件记录与财务行，一对同期版本须同时成立。三个研究阶段和相关补问明确禁止从有差异的同期数推导同比或自由现金流比较。不修改既有可比性计算与重述规则。
- `report_document.py` 在管理层章节用已核验本期结论定位，复核财务版本、引用及原件页。原分析与财报核对分列。财务质量章仅在原话和证据集合相同时关联说明。保留原分析的回购与分红限制，不重写已经保存的判断或置信度。
- `research.py`、`research_execution/model.py` 和 `model_format.py` 对单项协议恢复实行显式限定。标准流程仅在单章补写工单与实际请求指向同一目标时启用。整份综合、多章、材料覆盖、断言核验、未知提交沿用原限制。已存在的长度截断续写有独立条件。
- `desktop/src/app/useTaskWindow.ts` 从 `App.tsx` 接管任务窗口监听与模型列表，合并重叠关闭事件。读取队列失败时保留选择，清除上次提示的错误。设置页和三种语言的提示去除固定盘符。架构检查核验实际队列入口、后台执行计划、适配层导入和测试替身隔离。

下列日志和脚本均位于 `tmp/research-356/`。环境为 Windows x64、Python 3.15.2、Node 24.15.0。时间为 2026-12-13 北京时间。Python 使用 `PYTHONPATH=src;.;.build-tools`、`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`、`PYTHONDONTWRITEBYTECODE=1`、`PYTHONUTF8=1`。源码套件通用命令为 `python -m pytest -q -p no:cacheprovider --tb=short --basetemp=tmp/research-356/pytest-<组名> <文件列表>`，各套件有重叠，不累计。

| 要求 | 可复核操作 | 结果及输出 | 时间 | 状态 |
|---|---|---|---|---|
| R1 同期和全年数据 | `python tmp/research-356/compile_pdfs.py pdf-checked reuse workflow conch-checked-flow` 及 `check_delivery.py conch-checked-flow` | 核对 12 份原始 PDF 摘要，复用本地解析缓存。303 条事实，分析、反方、综合请求均含本期、两份同期、独立全年金额及区分标识。见 [请求核验](../../tmp/research-356/check-flow.log) | 10:18 | PASS |
| R2 历史报告与来源 | `conch.py conch-final` 读取只读历史样本的隔离副本并重开，核对三份输出 | [普通稿](../../tmp/research-356/conch-final/report.md)保留原话，附第 14、11、98 页链接。三章可见，缺失自评分数如实标记，原请求账本摘要不变 | 10:15 | PASS |
| R3 旧库和普通流程 | `old_db.py old-db`，另用 R1 的本地原始应答演练一次标准研究 | [四个历史副本](../../tmp/research-356/old-db.log)三份补表且各一次备份，已有表的副本未备份。原研究、工件、请求与预留摘要保持一致。[研究回放](../../tmp/research-356/flow.log)五份录制应答、18/18、40 条结论，重开一致 | 10:09、10:18 | PASS |
| R4 主要回归 | 依次传入 [第一组](../../tmp/research-356/main-checked.txt)、[第二组](../../tmp/research-356/wf-final.txt) 全部路径并附加 `tests/test_comparable_evidence_356.py tests/test_architecture_contract.py` | [462 passed](../../tmp/research-356/regression.log)。新增负例和后续调整单独复测 | 10:18 | PASS |
| R5 Rust | 在 desktop/src-tauri，用 VS x64 工具链执行 `cargo test --locked --offline --lib` | [128 passed](../../tmp/research-356/rust.log) | 10:06 | PASS |

回放仅使用历史 QA 保存的响应。新请求的短编号按原件 URL、文档 ID、定位、期间、金额或原文等内容重绑，忽略新增的展示标记。没有连接真实模型，未证明线上一次成功率或节费幅度。沙盒内 Vitest 临时文件重命名和 Python 临时目录权限曾分别报 EPERM 和 WinError 5，正常权限下重跑。

### 补充验证与修复经过

| 要求 | 可复核操作 | 结果及输出 | 时间 | 状态 |
|---|---|---|---|---|
| R6 输出、检查点、架构 | [history.txt](../../tmp/research-356/history.txt) 列出的 6 份测试按上述命令执行 | [57 passed](../../tmp/research-356/history.log)。包含上版 23 个失败用例，现代存储以校验后的分块内容和收据核对，边界检查按请求体实际字节执行。17 分片逐一核对索引、总数、内容摘要和检查点，改提示或缺少请求证明均重新计算。桌面传输仅允许适配层；后台队列保留恢复计划和确认参数 | 13:49 | PASS |
| R7 相邻恢复 | [adjacent-final.txt](../../tmp/research-356/adjacent-final.txt) | [59 passed](../../tmp/research-356/adjacent-final.log)。覆盖字段与格式补偿、模型切换、未知请求和迟到候选。旧用例直接在分块指针中查正文，已改为校验解码后的完整对象 | 10:22 | PASS |
| R8 桌面组件 | 在 desktop 执行 `node node_modules/vitest/vitest.mjs run --maxWorkers=3` 与 `npm run build`，`NODE_OPTIONS=--no-experimental-webstorage` | [376 passed，1 处原有跳过](../../tmp/research-356/frontend-final.log)。新增队列查询失败、重复关闭与解绑检查。[类型检查与构建成功](../../tmp/research-356/build-final.log)，保留主 JS 大于 500 kB 的体积警告 | 10:20 | PASS |
| R9 部分结果与并发恢复 | `repeat_partial.py repeated-fixed` 重跑任务关注计数测试。另按 [release-stage.txt](../../tmp/research-356/release-stage.txt) 运行并发、报告选择和恢复回归 | 修复前 [20 次中 3 次失败](../../tmp/research-356/repeat.log)，修复后 [20 次均通过](../../tmp/research-356/repeat-fixed.log)。[185 passed](../../tmp/research-356/release-stage.log)，包括另一连接持有写锁时 4 种只读状态、合并和逐章补写、单章协议失败只补一次、重开不重发 | 13:49 | PASS |
| R10 最终源码复核 | `conch.py historic-final`、`compile_pdfs.py pdf-checked reuse workflow source-final`、`check_delivery.py source-final` | [旧稿三种输出](../../tmp/research-356/historic-final.log)重开一致，账本不变。[标准回放](../../tmp/research-356/source-final.log)完成 18 项，[请求和成稿](../../tmp/research-356/source-checked.log)均核对通过 | 13:50 | PASS |

在上版 23 项外，扩展测试发现一项旧断言把合并补写绑定到固定调用数，现分别验证共享请求与逐章请求。另有任务偶发从部分完成落入失败，定位到读取尚无发布版本的报告时，即使零行也会写入定位表。`storage_report_selection.py` 现就地读取已有位置，临时计算旧索引信息，仅在冻结版本时落库。未更改用户库或重发旧请求。已清理本次 12 个临时数据库副本，保留脚本、导出、摘要和日志。

## 输入快照和交付

基线 `27d4bc6b1ed5c0988d03c96423fb7b67e95bbacd`，分支 `codex/release-openthesis-3-4-0`，基于含历次未提交改动的工作树。13:50 运行 `python scripts/generate-release-snapshot.py 3.5.6 comparable-evidence-and-recovery`，构建前 [22,939 项输入](../../tmp/research-356/snapshot.log)，SHA-256 为 `7f0dfcd01b7e0d9f8b96586ddccd6a0e4561550644d7df50af622dd12587aef1`。

枚举 src、desktop、build_support、scripts、.build-tools、.cargo，包含 README.md、LICENSE、根目录 py、spec、toml、txt、json、lock、yml、yaml。逐路径排序，包含未跟踪项、Git 删除项、文件类型、模式、大小、链接目标和内容哈希。排除 .git、Python 缓存、desktop/dist、desktop/src-tauri 的 target、gen、resources/bin 以及 desktop/node_modules 的 .vite、.cache。两份 build-info.json 使用包内生成的真实字节补入，剔除开发占位。工作流记录、验收资料、临时目录和 ZIP 均不参与构建。

13:53 用最终代码按 R4 的命令再追加 `tests/test_partial_snapshot_356.py tests/test_single_section_356.py`，[472 passed](../../tmp/research-356/full-final.log)，用时 176.13 秒。R9 的补测覆盖旧索引读取与恢复，R10 复核三种报告格式。构建过程执行 `scripts/package-desktop.ps1 -SignatureMode unsigned-test -DeferRuntimeChecks`，保留隐私和压缩包检查，不启动软件。

### 在场测试安排

1. 在空目录解压下列同一哈希的候选包，启动桌面，核对关于页版本与构建标识。用隔离数据目录检查首次启动及 PDF 子进程就绪情况。
2. 在旧库副本中重开海螺水泥报告，查看管理层与资本配置的财报核对，打开三份原件对应的页面。核对财务质量章交叉说明、历史假设、导出和再次打开。不得重发紫金两笔未知请求。
3. 单独建立新研究，观察标准流程、各次请求和 18 项完成状态。已有正文不应被单章补写覆盖，若出现提交结果未知、异常重复或超出预算即停止。另用隔离任务检查等待处理、取消、退出保存及重开恢复。
4. 记录测试所用 ZIP 的 SHA-256、结果和问题。真实结果未确认前保留待验收和禁止上传状态。

### 首包作废记录

13:55 首包 SHA-256 为 `14a642b572253402ec77ae801f1b9fe22ec02d40d75947c77d2c802adde45ec0`，对应输入清单 `abcb10966d98605e0c326c2c398f2cfd87ea4120197d39af8212bc7bd81a6605`。首包和证据移入 [superseded](../../tmp/research-356/superseded/)。包内 271 项测试通过，旧稿与标准稿逐字节一致，但[跨进程比较](../../tmp/research-356/superseded/source-package-comparison.json)发现第 3、4 份请求各有 16 个结论对象的键序变化。JSON 内容等价，实际请求摘要可能不同，会影响检查点复用。13:57 作废首包，相关验收和构建绑定重置为 PENDING。固定 `research_execution/local_corrections.py` 补全事实和计算结果的字段顺序，再以不同哈希种子复跑。

### 重建前的核验

- 13:58 用 `tests/test_comparable_evidence_356.py`、`tests/test_verified_synthesis_gaps_353.py` 与 `tests/test_research_depth_348.py::test_local_correction_derives_numbers_and_rejects_unknown_formula_and_references` 复核补全事实和计算结果顺序，[38 项通过](../../tmp/research-356/order-unit.log)。再将这些文件与 history.txt、`tests/test_single_section_356.py`、`tests/test_research_input_stability_311.py`、`tests/test_usable_model_output_353.py` 一起运行，[131 项通过](../../tmp/research-356/order-final.log)。首包前的 472 项是前次工作树的结果，本次重测覆盖变更所涉路径。
- 13:58 至 13:59 分别用 `PYTHONHASHSEED=356`、`761` 执行 `compile_pdfs.py pdf-checked reuse workflow seed356` 与同命令的 seed761 变体。两轮均完成 18 项。执行 `compare_wires.py seed761`，[五份请求与两份成稿逐字节相同](../../tmp/research-356/different-seeds.log)。再次生成构建前输入清单，22,939 项，SHA-256 为 `bf6071ecfdd6c365c3174043932325b818d8469eb31495ad1cb29e62aff73550`。与首包前清单比对，仅本地补全模块有变更。清理首包试验生成的另 5 个临时数据库副本，保留输出、脚本和只读原始样本。

## 3.5.6 最终便携候选包 RC2

2026-12-13，以下为本次交付给用户和 QA 的唯一测试包。RC2 仅用于区分重建次数，应用版本保持 3.5.6。测试时应按完整 SHA-256 识别文件。

- [Windows x64 未签名便携测试包](../../installer-output/OpenThesis-3.5.6-windows-x64-portable.zip) 共 43,407,382 字节。[SHA-256 校验文件](../../installer-output/OpenThesis-3.5.6-windows-x64-portable.zip.sha256) 对应 `16bacdd5d6289f1c2567111d4924bfee569ef50cce689049a85c6a01c07b08cd`。
- [最终输入清单](comparable-evidence-and-recovery-3.5.6-inputs.jsonl.gz) 共 22,941 项，含包内两份生成资源的内容摘要。清单 SHA-256 为 `9d85d6fa7ee7c319e45529f04c53e7c03ea9dc6a8fdeafec5c09ef02378ba12d`。
- [构建绑定](../../tmp/research-356/binding.json) 记录构建标识 `f90e3b9e61244391f3764e440d6e8d5e33c1650ad6d9c4de8cb9e5133d8a4ae3`，构建时间为 2026-12-13 13:59:27 北京时间，基线及分支同上。工作树包含未提交改动，复核以清单为准。

| 要求 | 可复核操作 | 结果和证据 | 北京时间 | 状态 |
|---|---|---|---|---|
| R11 构建与隐私 | `scripts/package-desktop.ps1 -SignatureMode unsigned-test -DeferRuntimeChecks`，再执行 `python tmp/research-356/bind_package.py` | [重建日志](../../tmp/research-356/package.log)中禁带数据条目及凭据或个人信息命中均为 0。 [清单绑定](../../tmp/research-356/bind.log)核对 480 个归档条目的 CRC，全量比对构建前输入，仅新增两份生成的构建信息 | 14:01 | PASS |
| R12 静态版本 | 对 ZIP 内桌面主程序与后端程序读取 PowerShell `VersionInfo.ProductVersion`，核对桌面二进制中的构建标识、包内资源及清单 | [两个产品版本均为 3.5.6](../../tmp/research-356/pe-version.log)，[构建标识一致](../../tmp/research-356/final-binding.log)。未启动程序 | 14:01 | PASS |
| R13 包内模块回归 | 设 `PYTHONPATH=.build-tools;.`，在 tmp/research-356 的 [frozen_tests.py](../../tmp/research-356/frozen_tests.py) 后传入 `-q -p no:cacheprovider --tb=short --basetemp=tmp/research-356/pytest-packed-rc2` 及 [packed.txt](../../tmp/research-356/packed.txt) 中的用例 | [279 项通过](../../tmp/research-356/packed-tests-rc2.log)。核对后端程序字节后用本机 Python 3.15 从包内 PYZ 载入业务代码，未混入源码目录的业务模块。各轮测试有重叠，不累加计数 | 14:02 | PASS |
| R14 旧报告 | `frozen_tests.py script tmp/research-356/conch.py packed-conch-rc2` | [历史稿核对](../../tmp/research-356/packed-conch-rc2.log)确认两个同期版本、全年值和三处原件定位，账本摘要不变。普通稿、技术稿和 HTML 与源码输出逐字节相同 | 14:01 | PASS |
| R15 一次标准研究离线回放 | `frozen_tests.py script tmp/research-356/compile_pdfs.py pdf-checked reuse workflow packed-flow-rc2`，再执行 `check_delivery.py packed-flow-rc2` 与 `compare_wires.py seed761 packed-flow-rc2` | [回放](../../tmp/research-356/packed-flow-rc2.log)使用五份已录制的应答，研究完成，18/18 项有答复，共 40 条结论。[核对报告与证据](../../tmp/research-356/final-delivery.log)通过。与哈希种子 356 和 761 的源码输出比对，[五份请求和两份成稿逐字节一致](../../tmp/research-356/wires-final.log)。可查阅[普通稿](../../tmp/research-356/packed-flow-rc2/report.md)与 [HTML](../../tmp/research-356/packed-flow-rc2/report.html) | 14:03 | PASS |
| R16 交付复核 | `python tmp/research-356/verify_final.py compare` | [校验记录](../../tmp/research-356/final-check.log)核对包和清单的摘要、关键模块、历史稿与本文本地链接 | 14:04 | PASS |
| R17 在场验收 | 依照上文的在场测试安排，使用本节所列哈希的 ZIP | 桌面冷启动、界面显示版本、包内 PDF 子进程、真实研究及用户操作待测。未启动实际桌面或调用在线模型，未重发紫金的两条未知提交 | 待测 | PENDING |

本次仅交付本地候选包及对应校验文件。两份同期金额的差异原因尚无证据确认，历史稿保留原分析并另列核对结果。离线回放不能证明新任务在线一次成功率、实际用量或费用。尚无用户验收结论，未提交、推送或发布。

Acceptance: PENDING · User Test: PENDING · Upload Ready: NO · Publication: PENDING。



