> **2026-11-30 市场数据里程碑：** Windows 实际回执确认 QMT 2026-10-14～11-27 固定沪深 A 股 5,225 证券、**262/262 批首次处理完成**；此前的 110/110 测试通过，合计 5,191 只具有已校准 1min 私有分片、34 只隔离待诊断。注意「首次处理完成」不等于所有股票日可交易；准确的 1m、QMT 原生 1d 和隔离分类要看 262 批 SHA 验证后的覆盖报告。新增 `qmt_backtest_incremental.py` 与 `run-qmt-backtest-incremental.ps1`：继续使用原始固定股票清单，明确准备独立的 2026-11-28～11-30 下一交易窗口，默认只读，显式双标志才允许 QMT 缓存下载和项目私有 241 根已校准分片；禁止未来日期、重复日期窗口、反复下载或覆写购买原件。新套件扩至 **127 项离线测试（尚未在用户 Windows 执行）**。下一阶段优先日增量、缺失记录分类和 BackTestPlatForm 实际对接。\n\n> **2026-11-29 最新 QMT 连续回填进度：** Windows 的 108/108 回归 PASS，现已按固定计划完成第 0–75 批：**76/262 批、1520/5225 只股票**，其中已有已校准 1min 私有分片的股票 1508 只、累计隔离 12 只。下一阶段 `run-qmt-backtest-continuous.ps1` 已增加只读汇总：SHA 校验全部已完成批次并输出隔离证券代码/原因、1min/独立1d 精确股票日及缺口，固定原计划 SHA `5046ad9c3a5b9025dc2496f9a2a4475c3cc768d3668258f77e79840308817b59`。合成测试现已扩展到 **110 项（尚待本机新版本验收）**，用户可显式 `-Mode run -MaxBatches 186` 从第76批连续处理余下186批；异常立即停止、不重做成功批次、不覆盖原购买 Parquet/H5。\n\n> **2026-11-29 已通过真实全市场首批 20 只回填**：94/94 离线回归 PASS，5225 只/262 批原始市场计划 SHA `5046ad9c3a5b9025dc2496f9a2a4475c3cc768d3668258f77e79840308817b59`，第 0 批完整原生 1m 股票日 660/660、QMT 1d 654/660、已校准私有回测 1min 660/660。下一阶段新增 `ParquetLiveSync/run-qmt-backtest-continuous.ps1`：默认只读计划与 **108 项新离线用例（尚未在用户 Windows 验收）**，显式 `-Mode run -MaxBatches 25` 使用本地不可变 262 批计划，自动从下一个未完成批次连续运行，跳过前严格验证每个已完成分片 SHA/股日覆盖，出错立即停止而不重下，只有确有缓存下载尝试凭证时才可 `-Mode recover`。原付费 Parquet/H5 不写。\n\n> **2026-11-29 Windows 首个真实回测链成功：** 85/85 离线测试通过；3 个股票 2026-10-14～11-27 各有 33×241 原生 1m，共 23,859 分钟行，已按 0ms、volume×100、amount×1 校准为私有回测数据；`600000.SH` 查询 7,953 行 PASS。QMT 1d 仅 93/99 股票日，其中 `000001.SZ` 11/20～11/27 六个交易日无 QMT 日线。新增 `qmt_backtest_stockday_coverage.py` 只读按股票日统计真实缺口，并接到每个 20 只的回填批次回执；`run-qmt-backtest-market-batch.ps1 -Mode plan` 只读查看 94 项离线回归 + 三股实际覆盖 + QMT 沪深 A 股全市场计划，`-Mode run -StartBatch 0 -MaxBatches 1` 显式下载首组 20 只，`-Mode recover` 仅缓存恢复。**新增的 94 项总回归及全市场首组尚未在用户 Windows 验收；不宣称已完成全市场。**\n\n> **一键 Windows 验收 / 当前市场补缺：** `ParquetLiveSync/run-qmt-backtest-first.ps1 -Mode inspect` 验证新增 85 项合成测试与 QMT 缓存中 2026-09-30 三类别购买源校准；仅 `-Mode download` 才按双开关显式下载 2026-10-14～11-27 三只锚点 1m/1d，构建私有已校准 1min 并做跨 cutover 回测查询，`-Mode recover` 不触发历史下载。全沪深 A 股 20 股票/批计划可由 `ParquetLiveSync/qmt_backtest_catchup.py --action plan` 获取，实际执行须显式 `--action run --download --allow-qmt-cache-mutation`，默认限一批。未在用户 Windows 执行新代码，旧付费 Parquet/H5 不改变。\n\n> **2026-11-29 当前回测优先路线（新独立 Draft 分支，尚未 Windows 实机验收）：** 停止将 11/13 每次三只 QMT 原生分钟线恢复作为回测入库前置条件。先保留原始购买 Parquet，批量用 QMT 补齐 2026-10-14 至最近有效交易日的 1m/1d，独立私有分区保存并列出缺口；经过购买版 241 颗粒度/量额校准后提供回测只读联合视图，再补八周期与日更。详见 [QMT 批量补缺与回测优先设计](docs/QMT_BULK_BACKTEST_PARQUET_DELIVERY_20261129.md)。当前新入口 `ParquetLiveSync/qmt_backtest_bulk_private.py` 只负责首轮只读预检/重叠对照、双开关受控小批缓存下载与**未获购买语义认证**的原生私有 Parquet 暂存；不得视为已交付回测联合库或生产迁移。\n\n# AStockDataTools

> **实机校准进展（2026-11-29）：** 51/51 已有离线回归 PASS；2026-09-30 三锚点 QMT 原生分钟 **241/241**，时间偏移 **0 ms**，对齐原购买源 `volume ×100, amount ×1`。新模块 `ParquetLiveSync/qmt_backtest_calibrated_overlay.py` 提供 `seal`（QMT 缓存与购买源重叠只读 + 私有封存）、`build`（把已验 241 原生私有 shard 转为已校准私有 1m）与 `query`（2026-10-13 以前购买原件 + 10-14 起 QMT 私有补丁的只读查询）。新增 55+17 项测试尚未在用户 Windows 实测，首批真实 October/November 全市场回填尚未完成；BJ 暂不进入已校准层。旧 240 物理市场数据库不迁移。\n\n> **2026-11-01 最高优先级主线：** 保留原购买Parquet不动，以H5补缺生成新统一Parquet，再从新Parquet生成原生Hikyuu H5镜像并核对day/1min/5min一致，最后以TDX增量更新两者。日线私有版本14,137,981条已验，镜像和分钟仍待交付。详见[主线唯一执行计划](H5ParquetReconciler/docs/MAINLINE_PARQUET_H5_TDX_20261101.md)。


A股行情数据本地处理与校验工具仓库。工具源代码、合成测试和文档在GitHub保存；**付费行情和本地数据库不上传仓库**。

## 工具目录

### [H5ParquetReconciler](H5ParquetReconciler/README.md)

Hikyuu H5 与购买的年度Parquet行情的全量覆盖、时间差集、重叠K线量价冲突核对。当前支持日线、1分钟、5分钟的本地只读报告，并有断点续跑；下一步按需求文档开发格式转换、数据并集以及增量维护。

- [完整需求与验收标准](H5ParquetReconciler/docs/REQUIREMENTS.md)
- [Windows运行指南](H5ParquetReconciler/README.md)
- [数据格式及局限](H5ParquetReconciler/docs/TECHNICAL_NOTES.md)
- [开发路线与当前任务](H5ParquetReconciler/docs/ROADMAP.md)

Parquet冷查询A/B目前支持**反序交叉复核与源文件stat清单指纹检查**：两次基准分别按RowGroup优先、Arrow优先运行，再用[只读反序验收工具](H5ParquetReconciler/docs/2026_PARQUET_COLD_AB_REVERSED_ORDER_AUDIT.md)核对两份安全摘要。仅能判断单次观测方向，不能因此自动切换生产引擎；付费原始行情不上传。

该工具不负责自动认定哪个数据商更正确，也不会直接覆盖原始H5或Parquet。
