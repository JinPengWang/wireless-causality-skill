---
name: analyze-wireless-causality
description: >-
  适用于跨协议、跨厂商的无线性能诊断，包括自适应控制决策、调整迟缓或无效、音频卡顿、吞吐下降、抖动、恢复缓慢、设备差异及端到端瓶颈，也用于字段解释、测量比较、工程原因诊断及数据支持的干预效应问题。
---

# 无线性能调查

将无线性能问题转化为有价值的工程解释或所需的测量答案。结合实际观测、系统机理和上下文形成有理由的当前判断；仅在计算能解决影响决策的具体问题时执行定量分析。由当前请求决定分析范围、方法和停止点。

## 1. 让工作匹配请求

| 请求的分析 | 范围与停止点 |
|---|---|
| 解释单个字段或核查一项能力 | 检查来源定义、编码、单位、取值与覆盖范围，直接作答并说明不确定性；工作区、台账与报告按需选用。 |
| 描述或比较测量结果 | 审计所需输入，建立可比定义和观测支撑，报告差异及不确定性。 |
| 探索问题 | 执行第 6 阶段轻量首轮排查，保留普通案例与反例；证据不足以支持明确现象时如实说明。 |
| 诊断现象 | 给出当前最合理的机理过程、优先级、最强替代及会改变判断的证据（第 7 阶段；仅在有判别价值时引入第 8 阶段计算）。 |
| 估计干预效应 | 先定义目标并评估可识别性；若不可识别（`not_identified`），仍在实际支持范围内交付工程判断或描述性结果。 |

交付形式独立选择（简洁答复、结构化分析，或 Markdown/HTML/JSON/PDF 正式报告）。描述性正式报告可设 `findings: []`。需保留运行记录时，在 manifest 中记录 `task`、`investigation.requested_scope`、`report_language` 和 `report_formats`。

### 工程判断准则

- 诊断开篇先给当前最倾向的解释、相对最强替代更适配的理由，以及最优先的下一步核查。
- 用自然语言清晰区分**观察事实**、**工程判断**（“我目前的工程判断是……”）、**工作假设**和**已识别效应**。
- 有价值的定性工程判断不以新计算、统计显著或已识别因果效应为前提；禁止虚构确定性、强排优先级或用空泛免责声明代替推理。
- 按需参考[诊断推理](references/diagnostic-workflow.md)与[系统机理](references/mechanism-reasoning.md)，不强制候选数量或固定后端。

## 2. 快捷命令行门面（`awc`）

全部可复用工具位于 `<skill_root>/tools/`，需 Python 3.9+（见 `tools/requirements.txt`）。每次运行必须在 Skill 之外创建独立的 `<run_root>`（`tools/`、`logs/`、`results/`）。推荐使用统一门面 `awc.py` 减少配置样板与手工哈希错误：

```text
# 1. 环境体检、依赖检查（workbook/images/plots/parquet/pdf）与源码目录卫生检查
python -B "<skill_root>/tools/awc.py" doctor --require workbook --require statistics --require plots --require images

# 2. 初始化外部独立运行工作区与运行清单
python -B "<skill_root>/tools/awc.py" init-run --run-dir "<run_root>" --question "..." --task diagnose --protocol sle --language zh-CN

# 3. 自动填充/核验请求或台账中的所有 SHA256（发现哈希漂移默认拒绝，除非显式 --update）
python -B "<skill_root>/tools/awc.py" lock-hashes --file logs/window_request.json --in-place

# 4. 从运行产物自动生成 v3 证据台账草稿骨架（自动填 provenance 与哈希，绝不编造结论）
python -B "<skill_root>/tools/awc.py" draft-ledger --run-dir "<run_root>" --output logs/evidence_ledger.draft.json

# 5. 一键验收（数值核验 + 台账校验 + HTML 版面校验 + 阅读版一致性校验）
python -B "<skill_root>/tools/awc.py" verify-all --ledger logs/evidence_ledger.json --presentation logs/presentation.json --html results/diagnosis.html --audit results/diagnosis.audit.json --static-only
```

执行工具时以 `run_root` 为工作目录，并以绝对路径调用 `<skill_root>/tools/*.py`。新请求推荐显式配置 `"path_base": "request_dir"`，使配置文件内路径一律相对该配置文件目录解析；详见[路径契约](references/tool-contracts.md#working-directory-and-path-bases)。

## 3. 调查工作流

### 阶段 1 — 隔离可复用知识与单次调查
仅访问用户授权输入；原始与私有数据保持只读且绝不提交到 Skill。通用规则与协议模板放 Skill 与 `protocols/`，字段定义放经核对的适配/画像文件，单次文件选择、时钟、阈值与参数放 `run_root`。正式诊断严禁读取评测答案、评分标准或历史报告结论。

### 阶段 2 — 核验运行环境与工作区
使用指定 conda 环境或 Python 解释器且不修改原环境。重负载处理前运行 `awc.py doctor` 或 `check_environment.py --require ...`。步骤失败时检查状态和保留输出，仅在来源与配置 provenance 一致时复用既有产物。

### 阶段 3 — 框定任务与测量契约
聚合或解释机理前先明确字段含义、观测端、方向、单位/编码、统计区间、缺失哨兵值与派生关系（[字段语义适配](references/field-semantics.md)、[测量契约](references/measurement-contract.md)）。
- XLSX 审计：`audit_workbooks.py`（核对 `status`、抽样/全扫及声明越界）。
- 字段画像绑定：`field_semantics.py`（支持 CSV/TSV/XLSX/JSONL/Parquet 与显式 `source.encoding`，如 `gb18030`）。

### 阶段 4 — 评估数据能力与预处理
将所需能力标注为 `available`、`conditional` 或 `unavailable`，继续推进可行的基础检查。
- 数据质量画像：`quality_profile.py`（密度、时间倒序、空洞、疑似重复键；绝不静默删改数据）。
- 声明式无线底层预处理原语（零静默猜测）：
  - 累计计数器差分与 8/16/32/64-bit 回绕/重置切分：`diff_counters.py`（[模板](assets/counter_diff_request.template.json)）。
  - 经核对的线性时钟对齐与不确定度边界传播：`align_clocks.py`（[模板](assets/clock_align_request.template.json)）。
  - 固件/串口/Hilog 半结构化文本日志流式正则抽表：`extract_log_table.py`（[模板](assets/log_extract_request.template.json)）。
- 协议插件：[protocols/README.md](protocols/README.md) — IEEE 802.11（[Wi-Fi 帧分析](references/wifi-analysis.md)、`wifi_frames.py`）与星闪 / NearLink SLE（[SLE 控制指南中文版](references/sle-controls.zh-CN.md)、[protocols/sle](protocols/sle/README.md)）。

### 阶段 5 — 构造可比较的测量窗口
通过 `field_profile` 将已核实缺失编码同时透传至 `quality_profile.py` 与 `build_windows.py`（[请求模板](assets/window_request.template.json)、[指标与时间](references/metrics-and-time.md)）。统一层级、方向、入选条件、网格和分母；仅在核实语义等价后使用共享 `measurement_id`。大规模运行可开启 `"compact_source_rows": true` 与 `--compact-json` 压缩体积。

### 阶段 6 — 先比较现象，再解释原因
检查分布、缺失、趋势和低性能时长，保留普通案例与反例（[比较与事件](references/comparison-and-events.md)）。
- 配对与汇总对照：`compare_runs.py`（时长加权或计数池化、独立配对差与共同支撑核对）。
- 阈值越限检测：`detect_events.py`（默认严格全覆盖连续性；确需按 `min_coverage` 放宽时显式传 `--allow-partial-coverage`）或可选[阈值异常专题流程](references/performance-excursions.md)（`profile_excursions.py`）。
- 可视化：`plot_windows.py`（ECDF 与分运行时间线）及 `plot_results.py`（已有比较/因果结果）。

<a id="7-生成并检验相互竞争的机制"></a>

### 阶段 7 — 形成并修正工程解释
沿实测路径（供给、服务、排队/超时、共享资源、反馈适应、观测偏差）推演机理（[端到端调查](references/end-to-end-investigation.md)、[event_analysis.py](references/tool-contracts.md#implemented-tools)）。
- **自适应控制诊断**（[adaptive-control-diagnosis.md](references/adaptive-control-diagnosis.md)）：区分初始扰动、控制响应（触发资格 → 决策 → 执行生效 vs 业务截止时间）和残留伤害。
  - 有明确事件码时：用 `control_log.py --diagnose`（[control-log.md](references/control-log.md)）或 `control_response.py` 做精确区间时序核算。
  - 仅有周期状态上报时：用 `state_contrasts.py`（[state-contrasts.md](references/state-contrasts.md)），可配置 `followup_steps > 1` 与 `recovery_hold_steps` 观察多周期延迟生效与持续恢复，重点挖掘“未调却恢复”与“调后仍恶化”反例。
- **星闪 / NearLink SLE 专项**：优先核查**发射功率**、**跨频段选择**与**频段内选信道/跳频**，与 PHY 速率及媒体码率严格区分（[SLE 控制诊断](references/sle-controls.zh-CN.md) / [English](references/sle-controls.md)）。
- 用[证据与因果推理](references/evidence-and-causality.md)界定判断边界；当决策获支撑、观测无法继续区分或达范围限制时收尾。

<a id="8-选择合适的调查后端并执行"></a>

### 阶段 8 — 仅在有判别价值时启用定量后端
按需调用 `causal_analysis.py`（[因果调查](references/causal-investigation.md)、[请求模板](assets/causal_request.template.json)）：
- `adjusted_association`：逐录制线性调整 + 独立单元聚合（不输出伪 window-iid p 值）。
- `lagged_prediction`：规则时间网格上的前向留出与整独立单元留出预测 MSE 变化。
- `paired_contrast`：独立配对对比；2–16 对文档化 `randomized_paired` 走精确全枚举置换检验，>16 对支持显式固定种子蒙特卡洛置换（`mc_permutations` + `seed`）与 Holm 多重检验校正。
- `binned_nonlinear_association`：显式切分点或分位数分箱，刻画无线悬崖/饱和非线性关系。
- `binary_outcome_association`：面向 0/1 结局（如音频卡顿）的非调整或分层 Mantel-Haenszel 风险差分析。

保留失败、阴性与不稳定尝试，严禁将确定性派生量、中介或碰撞变量作为控制变量。仅在需要条件时间序列图发现时参阅[Tigramite 集成规范](references/tigramite-backend.md)。

### 阶段 9 — 核验论断并交付可复现产物
正式报告采用 [v3 证据台账](assets/evidence_ledger.template.json)（[证据契约](references/evidence-claims.md)）与 [v3 展示配置](assets/report/result_presentation.template.json)（推荐 `claim_index: sidecar`，见[报告设计](references/report-design.md)）。
1. **实质与数值复核**：运行 `verify_claims.py`（或 `awc.py verify-all`），并按[实质复核](references/diagnostic-review.md)核查措辞、单位与图表支撑。
2. **导出与版式审查**：用 `write_report.py` 导出 JSON/Markdown/HTML；用 `check_report_layout.py` 与 `check_reader_edition.py` 检查桌面/窄屏排版、PDF 与伴生审计一致性。
3. **不可变快照与对外脱敏**：用 `snapshot_report.py` 冻结可离线重导出快照包（对外交付时附加 `--redact-paths` 脱敏宿主机绝对路径与用户名，同时完整保留包内 SHA256 与 `reexport.py` 离线重导出能力）。

分别记录执行、数据能力、问题回答完整度和交付质量。

## 4. 扩展与维护边界

只补齐最小缺失适配器或经验证方法并复用既有契约（[扩展验收标准](references/tool-contracts.md#extension-acceptance)）。通过 `python -B "<skill_root>/tools/run_tests.py" --suite fast|slow|all` 执行分层回归。严格保持通用规则与评测答案隔离（[维护评价说明](benchmarks/README.md)），绝不依据留出答案调参。
