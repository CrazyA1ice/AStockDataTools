# QMT 241 根与购买 Parquet 原始 241 根对齐：物理 1min v2 契约

## 业务决策与证据（2026-11-28）

- 用户明确要求：**今后新写入的 1 分钟物理 Parquet 必须保持独立 09:30 + 09:31–15:00 共 241 根**，统一到原购买 Parquet 的记录颗粒度。
- 已验收原购买 `2026-09-30`：**5,650/5,650** 股票日为 241 根、09:30–15:00；09:30 双正 5,456、双零 194、无量额混合、无重复键。原购买月份 `2026-09.parquet` 原样保留。
- 已验收旧增量 `2026-11-12`：**5,217/5,217** 股票日为 240 根、从 09:31 开始。这是旧转换器的真实输出，不是购买版 241。
- 2026-10 的 TDX/购买版实测发现 **TDX 原生 240 END** 对应购买版 09:30+09:31 合并后的第一根，已完成多只股票日和独立 48 根五分钟交叉核对；但存在常规分钟 High 跨源差异反例，不宜将诊断视图直接冒充购买版原始格式。旧 240 内存投影视图仍保留，**不得写入购买 1m 物理存储**。
- QMT 自带的原始 241 完整网格已经在历史阶段保存了 SHA 绑定私有月数据；本次不下载/不修改原始 QMT 缓存，不重新抓购买历史。

## 本分支的实际源码改动

1. `market_month_storage.adapt_native_241_private`：新物理源接入保留每一条 K 线的原始独立记录；严格验证每股每交易日 241 个准确分钟标签、时间精度、OHLC 价格几何、成交量/成交额非负及同时有无。09:30 有成交保留、09:30 零量额也保留；不从 240 补造。
2. `update_market.normal_qmt_day`：新日增量只接受 QMT 原生 241，应用既有购买版成交量额因子；严格要求真实 09:30–15:00 格点及零分钟位移（历史时间位移如果非零，必须另行验证购买版 241 锚点，不能擅自把 09:30 变成 09:31）。独立 DAY 日线成交量额及价格核验仍在；09:30 价格不符仍隔离，不能自动以首笔成交覆盖。
3. `stage_day`：临时日源及 SHA 回执改为 **241/股日** 并带 `minute_grid_contract=purchased_241_opening_plus_240_end_v2`。原 240 私有日文件虽 SHA 正确，也不会被当成新版复用。日线来源抽样 `sample_check` 继续单独检查价格差异，**它不是 09:30 的业务来源认证**。
4. `market_month_storage.install_month(...,minute_contract=PAID_241_CONTRACT)`：新的物理写入口在事务提交前，对整个暂存月文件只读扫描 **每个股票日准确 241 个独立时间键**，拒绝重复、错格点、缺分钟、异常日期或旧 240 数据混写；账本显式写入版本。旧月份存在但没有新版本标记时，在写临时数据前直接失败，**不覆盖旧 240 月文件，不更改旧账本**。
5. `market_derived_cycles.aggregate_stock_day`：**直接读取物理 241**，首个高周期窗口一次性纳入独立 09:30 和随后 5/15/30/60 根常规分钟，其他窗口各包含 5/15/30/60 根；最终生成 48/16/8/4 根，检查 OHLC/量额守恒。即使 09:30 量额双零也保留其价格对首个高周期 OHLC 的影响，除非相应业务规则经过独立认证。物理 1min 永不折叠；高周期继续沿用供应商已校准的输出时间偏移与量纲。
6. `market_sources.json` 将目标契约改为 241。既有 legacy `adapt_241_private`、`_fold_241_day` 保留作为 **TDX 对照和高周期内存计算**，不能作为新 1min 入库通道。旧批次 SHA 和所有被隔离股票日均不被自动视为修复。

## 必须明确的迁移边界

**此分支是代码契约改造，不是已有生产月文件的原地改写。** 已有 `2026-10.parquet` 和 `2026-11.parquet` 的旧 240 根格式与其旧 SHA/账本，必须先独立固定并恢复原生 241 候选来源，完成全交易日覆盖、同日 09:30/09:31 逐字段与购买锚点核对、日线全量守恒、5/15/30/60 聚合复核、旧月备份/回滚和显式批准，才能在单独受控事务中切换。不能把旧 240 文件变成 241 的办法是补一根空白 09:30；应使用旧 QMT 完整 241 原始来源重新构建。2026-10 的 H5/购买混合历史片段可能没有 241，遇到不完整一律保留、报告缺口，不补造。

**安全结果**：若在原有 240 月数据上直接使用新版自动日任务，预期先得到 `EXISTING_240_MONTH_REQUIRES_EXPLICIT_241_MIGRATION`，而不是继续更新。该拒绝是保护旧 SHA 的设计，不是行情源错误。单独 Windows 验收通过且迁移完成之前不得切换生产计划任务至此分支，不得声称已完成生产切换。

## 独立工作树只读迁移清单所需的真实路径

**不要使用独立 worktree 下的默认 `work` 目录** 来审查你正式数据；迁移清单 CLI 现在明确要求两个来源路径：

- `--workspace D:\\ChatGPT\\AStockDataTools\\ParquetLiveSync\\work\\market_update`：正式增量程序的 SHA 提交账本目录。
- `--stage D:\\ChatGPT\\AStockDataTools\\ParquetLiveSync\\work\\qmt_1min_market\\20261014_20261112`：早先已核验的私有原生 QMT 241 源及恢复回执。

`plan_paid241_legacy_month_readonly.py` 同时传入 `--root D:\\stock`、`--month 2026-11`，**仅读**旧 240 物理月 SHA、旧账本与原生 241 私有月 SHA；它仍不具备已入库 11 月全部日期/股票日完整覆盖认证，因此永不提供迁移 Apply。若任一旧文件/回执不存在或 SHA 不匹配应立即退出，而不是把空的新工作树误判成真实股票数据缺失。

## 2026-11-29：迁移只读预检发现的 detached-worktree 路径问题

Windows 固定 SHA `7a26d05d` 已实跑 **5/5 零成交边界测试和 823/823 市场回归全部通过**。随后的只读迁移检查返回 `QMT_SEALED_RECEIPTS`，说明并没有完成旧月转换，也**不能据此认定原始 QMT 回执已损坏**。

定位到历史函数 `qmt_1m_private_month_bridge.load_sealed_context(stage)` 曾使用执行代码的 `P.BASE/calibration/latest.json`。通过单独 Git worktree 运行时，`P.BASE` 指向隔离测试目录，而 `--stage` 指向正式仓库里的签名私有源，导致校准文件寻址错误。修改后**严格从用户明确指定的 `stage.parent/calibration/latest.json` 读取**，仍使用原阶段计划中的 `calibration_sha256` 验证校准本身，并逐个验证三份购买版校准锚点文件原 SHA。不得在校准源找不到时回退到当前工作树的缓存、不得默许 SHA 漂移。

新增 `test_market_qmt_sealed_calibration_stage_resolution.py`（5 个合成测试）：隔离工作树错误默认路径、校准 SHA 篡改、购买原件 SHA 篡改、禁止“备用校准”隐式回退、拒绝符号链接重定向。该修复在正式原目录中仍须实跑检验，若下一个更深层回执检查仍失败，继续报告具体阻断，不绕过。

## 2026-11-29：241 原生历史来源覆盖结论与旧日源只读审计

用户 Windows 已用固定 SHA `7bc74b611cb7259759c5021249c5c50051b0e3f8` 实测：校准路径测试 **5/5 PASS**、迁移诊断测试 **10/10 PASS**、完全验证通过原 QMT 私有月 SHA、原计划校准与恢复来源身份，获得 `MIGRATION_READONLY_PLAN_COMPLETE`。真实 2026-11 已入库旧月份 ledger SHA 为 `606a5773f5d2298b1928016d6d599953c4ed6ce9a191feb5586453bcc5bba83d`，ledger 记录 **18 个交易日期**，原固定 QMT 241 来源仅证明其中 **9 个日期 / 46,950 股票日**；另 **9 个日期**未出现在 2026-10-14..11-12 旧固定私有源内。`old_month_full_241_replacement_authorized=false` 与 `source_complete_for_all_old_stock_days_certified=false` 均为正确保护结果。这些缺口**只证明旧的固定来源不覆盖，不证明新日期 QMT 永久不可获取或日文件不存在**。

本阶段为原 `plan_paid241_legacy_month_readonly.py` 新增更可操作的**逐日来源清单**，打印旧月每日期已有的固定 241 股票日数、明确缺失日期，绝不把日期有部分 241 股票日等同于全股完整。同时新增可选 `--audit-legacy-daily-stages`（默认关闭，避免无谓重复哈希大文件），仅在已认证旧账本声明 `DAILY:<date>:<sha256>` 的那些缺口日期，检查已有私有 `market_update/daily/YYYY-MM-DD.json` 与 `.parquet` 的 SHA、schema、Footer 与声明 240/241 行数。**这类 SHA 验证仅说明私有日文件物理字节一致，不能恢复已被合并的真实 09:30，不能将旧 240 临时候选冒充 QMT 241 原生来源**；即使发现新 241 临时日文件，也仍没有独立进行完整格点/官方 DAY/股日普遍性认证，必须单独复核。

本阶段不自动枚举 QMT 二进制 DAT，不调用 `xtquant`，不下载、不自动填充 09:30、不写入正式/私有市场数据。未知日期的原生 241 只能通过 QMT 完整原始来源（已经物理缓存，或经额外批准重新下载）、按每股日的时标/六字段/日线守恒/官方对照，以及独立候选与旧版本安全备份建立证明链。候选构建之前，**迁移授权继续为 false**。

Windows 推荐先只跑修改的迁移模块单元测试 `test_plan_paid241_legacy_month_readonly.py`，再在显式旧源路径下只读运行 `--audit-legacy-daily-stages`。不必无理由重跑先前已经实测 **823/823 PASS** 的生产市场回归。

## 2026-11-29：11 月 13–25 日旧 240 股日缺口与 QMT DAT 原生可用性试探

用户 Windows 真实跑完 `--audit-legacy-daily-stages`，迁移专项 **20/20 PASS**；固定 SHA 的旧 11 月账本下，11/13、11/16、11/17、11/18、11/19、11/20、11/23、11/24、11/25 共 **9 个交易日**，各自已经留下真实日候选文件及可对上的账本 SHA 与 Parquet Footer。接收股日数依次为 **5215、5216、5216、5215、5216、5215、5212、5218、5206**，合计 **46,929 个旧 240 根股票日 / 11,262,960 行**。这些日源都被分类为 `LEGACY_240_DAILY_STAGE_SHA_VERIFIED_NO_0930_PROOF`，绝不把 SHA 匹配误认作 241 根来源证明。先前固定的 QMT 私有月源经审计只到 11/12（已证实 46,950 个原生 241 股票日）；来源缺口只出现在 11/13～11/25，现有账本本身没有这些日子的原生 09:30。

新增独立 `probe_paid241_nov_missing_native_cache_readonly.py`，以固定上述九个日期为目标，只试探原有 QMT 的 **三只历史校准锚点** `600000.SH/000001.SZ/688001.SH`，并复用此前已存在的 `qmt_local_dat_241_native_readonly` 解析与文件 SHA 验证。用户必须显式传入 QMT 本地主终端 `--data-dir`。每个证券仅在 `SH/SZ/60` 下查询允许的 `<代码>.DAT` 或 `<代码>.<市场>.DAT` 两种名称，**出现双份歧义直接拒绝**；文件读取前后各算 SHA、大小和 mtime，变动即拒绝。SDK 仅调用 `xtdata.get_local_data`，`period=1m`、`fill_data=False`，不调用下载、网络历史查询或修改行情库。但第三方 xtquant 自身可能维护诊断日志/状态，所以不能对 SDK 内部绝对零副作用做承诺。

对九天逐股票严格区分 `NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED`、`NATIVE_LOCAL_240_NO_SEPARATE_0930`、`NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED`、`NATIVE_LOCAL_NO_ROWS_FOR_DATE` 以及 SDK/schema 无法核验；检查 241 网格独立 09:30、分钟精度、六字段数值/时间唯一性、成交量与成交额同正同零。不输出行情价格，不修改 QMT DAT、原购买 Parquet、旧 240 月、任何日回执或任务计划。不读取逐笔 tick 目录。新增 **23 个合成测试**，必须先在 Windows Python+Arrow 环境运行，再触及实际 QMT DAT。

**阶段边界：探针最多返回三只锚点各九个日期（27 股票日）的格点可用性；即使 27/27 满足 241，它仍不证明其余 46,929 个股票日具备 QMT 原生源，更不代表购买版逐分钟 OHLCVA 已独立校准。** 仅对工具真实性与本地来源可用性作第一层判断。不得使用无 09:30 的 240 根物理文件补造 241。继续保持 `full_241_migration_authorized=false`。

## 2026-11-29：QMT 原生 DAT 试探的首次真实 Windows 反馈与安全诊断改进

在固定 SHA `b1f78e7b8a24acdca3a0289754cba5e8173d115d`，用户 Windows 已实跑 **17/17 本地探针测试通过**，旧 QMT native 适配器 **8/8 通过**。真实 `--data-dir D:\\software\\JHQMT\\datadir` 试探在输出任何逐股记录前，以 `exception_type=Exception` 与 `QMT_NATIVE_READONLY_UNKNOWN_ERROR_REVIEW_REQUIRED` 退出。**因此当时没有证据认定三只校准股票在九天中有或没有原生 241 根；不能把失败视为缓存缺失。**

源码核对发现，初始 `run` 把部分 vendor SDK 的宽泛 `Exception` 从 `xtquant` 导入或 `get_local_data` 原封不动逃到泛化 CLI 错误中，同时早期 CLI 未打印失败阶段。现仅增强只读探针：固定枚举 `INPUT/XTQUANT_IMPORT/SOURCE_SELECTION/SOURCE_SHA_BEFORE/SDK_LOCAL_READ/SDK_RETURN_NORMALIZATION/SOURCE_SHA_AFTER/REPORT_OUTPUT` 等非敏感检查点及第几个已知样本；SDK 导入的普通 `Exception` 变成 `QMT_NATIVE_READONLY_XTQUANT_IMPORT_FAILED`，SDK 调用的普通 `Exception` 则报告逐股 `NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED`（绝不算作无行情）。失败仍需经前后 DAT SHA 校验；源文件 SHA 不符、来源不允许、日期格点错误仍阻断。原始私有异常文本、股价、本地私有路径不打印；异常阶段是定位线索，不是行情来源认证。

新增 6 项合成测试（本工具现在 **23 项**）涉及 vendor 通用 `Exception`、SDK 导入错误、DAT 哈希前后异常、失败阶段精确归因及私有路径不泄漏。此前 **17 项已经在 Windows 实跑通过，新增 6 项尚待 Windows 实跑**。迁移仍未授权，不下载、不修复、不替换任何 240 根市场数据。

## 2026-11-29：QMT native 11/13 首日 169 根与 11/16–25 八日 241 根实机证据

用户固定 SHA `afbd3be352a139b312bc7d1368baac908e926695` 在 Windows：
- 新 native DAT 读取专项 **23/23 PASS**，旧 native 读取适配器 **8/8 PASS**。此前市场整体 823/823 与迁移 20/20 的实机结果仍保持。
- QMT 官方 `xtdata` 已连上本地服务：`127.0.0.1:58610`，返回 `XT_STOCK_FRAME`，不是 SDK 失败。
- QMT 主客户端本地 `D:\\software\\JHQMT\\datadir` 实际枚举到沪深 1 分钟 DAT **5,221 份（SH 2,317，SZ 2,904）**。仅证明文件物理存在，不证明所有证券都能读到每个指定日期的完整分钟。
- 三个购买源校准锚点 `600000.SH`、`000001.SZ`、`688001.SH` 的 1m DAT 均为 **134,216 字节**，SHA 前后没有漂移。三只在 **11/13 都只有 169 根**（与 241 相差 72），且在 11/16、17、18、19、20、23、24、25 **每天均为独立 09:30 的精确 241 格**。全局 27 个锚点股票日为 24 个精确 241、3 个不完整。**仅凭 169 数量无法确认缺的是开头、结尾还是中间区间；相同文件字节数也不能被冒充真实 QMT 内部格式认证。**
- 本地探索没有调用历史下载，没有写入任何正式行情月、原 QMT DAT、购买原件，也没有获得迁移授权。2026-11/13 现有原 240 股日来源依旧不能补出真实独立 09:30。

为缩小问题，新版 `probe_paid241_nov_missing_native_cache_readonly.py` 的只读日期结果附带：每个股票日期实际第一/最后一个 `HH:MM` 标签、相对目标 241 网格缺少多少根、最多六个**紧凑缺失时间段**和完整缺失段总数、额外格点数，以及 `observed_grid_is_strict_suffix`（是否恰好缺失从 09:30 起的连续前缀）。这是时间标签审计，不打印行情价量，禁止反推或合成开盘。相应新增 **6 个合成回归**（工具专项从 23 增至 29），测试准确 169 根后缀缺 09:30–10:41、169 根前缀与中段缺口的区分、跨午休分段、无行、全 241 和额外无效格点。**新增六项仍待用户 Windows 实测**。

下一步先真实读出三只在 11/13 的缺失标签区间：如属于共同前缀缺失，优先调查本地缓存是否统一截断；即便 11/16–25 的三只样本全部完整，也不能承诺全市场 46,929 个旧股日都能从 DAT 完整恢复。更不能自动替换原 SHA 绑定旧月。

## 2026-11-29：真实 29/29 通过、11/13 全部三股同缺前 72 根；开展多股票 DAT 可控普查

用户 Windows 在固定 SHA `aa09153b5c6c92a133e5340a46ac3ac4f34137bb` 实跑本地原生时钟探针专项 **29/29 PASS**。本机 `xtdata` 连接成功，三只历史锚点在 **11/13 均为 10:42–15:00 的严格 169 根连续后缀**，各自缺少 **09:30–10:41 连续 72 根**、`observed_grid_is_strict_suffix=true`、`offgrid_bars=0`。三只在 **11/16、17、18、19、20、23、24、25** 均为 **09:30–15:00 精确 241 根**。该结果确认三个样本的统一前段截断，并不证明全市场其他证券、全天量额日线以及购买源口径。旧 240 月源 SHA、已验收的 46,950 个此前原生股日和 46,929 个后续旧 240 股日仍按各自证据保留。

新增 `census_paid241_nov_native_dat_readonly.py`：显式 `--data-dir`，默认 `--max-stocks 30`，会先平铺列举 `SH/60` 与 `SZ/60` 中现存的 6 位代码 DAT；拒绝符号链接、非法名称、同一证券两种 DAT 名冲突。优先包含此前三只独立锚点，再对其余文件做沪深代码范围均匀抽样；最多允许用户**显式指定** `--max-stocks 0` 才检查当前所有本地 DAT，不会自动发起全市场海量 SDK 调用。对每只只请求 `xtdata.get_local_data(period=1m, fill_data=False)` 的 11/13～11/25 本地窗口，使用已有原生规范化与 241 精确分钟格点分型，对读取前后 DAT 完整 SHA、大小和修改时间比对；独立时间越界/量额混合错误不降级为无行。输出九个交易日的逐分类股票数、SDK/来源问题数和最多 12 个不含价格/成交量额的有界样本细节，少量进度；不创建结果文件、不读取 tick、不触发 QMT 历史下载，也不写正式行情或任意回执。xtquant SDK 可能自行维护诊断日志。

新增 `test_census_paid241_nov_native_dat_readonly.py` 的 **19 个合成用例**，测试跨沪深代码均匀样本、真实临时 DAT SHA、旧日截断/新日完整、来源文件双变体、符号链接、SDK 通用异常、越界与非配对量额硬性阻断、无数据误判、防泄漏和不写市场文件。**新模块及这 19 项尚待 Windows 实跑**；此前 29/29 实跑不代表新代码已通过。样本结果仅评估原生 DAT 缓存可能性，并未逐股核实旧 240 接受日全集、官方 DAY 六字段、购买版口径及高周期。迁移 `Apply` 继续不允许，保持 Draft。

## 2026-11-29：30 股实测 11/13 同步缺 09:30–10:41；旧账本股票日与 DAT 全量只读对齐

用户 Windows 已在固定 SHA `9ad53503c1eb8e66ef71e0168d652806d47be894` 运行：
- 多股票普查新专项 **19/19 PASS**；QMT `xtdata` 仍连接成功。
- 从本地 5,221 份沪深 native DAT 中按两市场代码分布选出 **30 只**，30/30 均成功本地读取，无 vendor/格式错误。
- **11/13**：30/30 分类为 `NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED`，已显示的有界样本均从 **10:42** 开始，是原始 241 网格缺 **09:30–10:41** 的严格 169 根连续后缀。**11/16、17、18、19、20、23、24、25**：各日 **30/30 为包含独立 09:30 的精确 241 根**。合计 240/270 个样本股日时间格完整，30/270 不完整。**日期 11/13 是统一缺前段的强烈样本证据，不是 5,221 只全部一致的事实。**
- 已用原账本与 SHA 验证的九个旧 240 日文件合计 **46,929 个接收股票日**，但 DAT 文件数本身与旧接受股票集合不能简单相乘：某证券 DAT 存在而某日原 240 被隔离，或原 240 已接收而 QMT DAT 不在本地，都有可能发生。

为从可控抽样进入全量证据，新建 `reconcile_paid241_native_dat_legacy_stockdays_readonly.py`：
1. 显式接收 `--root D:\\stock`、`--workspace D:\\ChatGPT\\AStockDataTools\\ParquetLiveSync\\work\\market_update` 以及 `--data-dir D:\\software\\JHQMT\\datadir`。**先独立核对原 2026-11 物理月 SHA 和正式账本，以及九天日候选的 ledger `DAILY:date:sha` 来源 ID、回执 SHA/总行数和每只股票准确 240 行。** 只流式读取 Parquet 的 `ts/symbol`，按 9 天逐日验证符号、合法时间日、整分钟、逐股票时间主键唯一性；不是从工作树的空目录、文件名列表或候选输出猜测接受名单。
2. 复用前期已经在 30 股上验收的 native DAT 只读普查器，默认仅在此综合核对流程下执行显式 full DAT 枚举（`--max-stocks 0`，总数有 6000 文件硬上限）。对每只 DAT 读取前后查完整 SHA/文件身份，SDK 仍只做 `get_local_data` 查询 **11/13–25** 的九天，不下载 QMT 历史、不写源文件。回调仅在 RAM 保存每只股票的各日源时间格分类，不持久化任何股票价格。
3. 将每日期旧账本真实已接收的股票集合与 DAT 日期格点分类精确连接，逐日统计：旧接收数量、找到完全独立 09:30 的 `EXACT_241...UNCALIBRATED` 数、缺 DAT/未检查数、SDK 失败、240/部分缺格/无行，以及 11/13 严格 169 根连续后缀数。**绝不把 DAT 存在但该旧日未被接收的股票算作待替换，也绝不把旧 240 重新推导成 241。**
4. 在 native 扫描结束后**再次**验证旧月份与九份日 Parquet 原始 SHA/ledger 身份，拒绝执行期间来源发生变更。完整本机数据可能较大、会持续读取大量 Parquet 与 DAT；代码只输出进度和有界汇总，不写任何候选、回执、缓存到市场目录，亦不执行正式更换。xtquant SDK 自身可能维护日志。
5. 所有核对结果仅是时间网格/股票全集交集；`full_month_source_values_certified=false`、`official_day_ohlcva_verified=false`、`purchased_241_semantics_verified=false`、`legacy_month_replacement_authorized=false`。即便全量 DAT 覆盖率很高，**11/13 缺前段的真实来源仍须独立合法补全**，此外还要完成独立 DAY 六字段对照、241 与 5/15/30/60 分钟规则守恒以及旧版本安全备份/事务审批才可能迁移。

新 `test_reconcile_paid241_native_dat_legacy_stockdays_readonly.py` 包含 **24 个合成测试**，覆盖历史 SHA、真实临时 Arrow 日文件、240 根唯一键、不可混入缺失日或无效证券、对源/回执篡改硬阻断、原 241 与旧 240 股票集合逐股日对齐、原生 169 不伪装 241、SDK 失败单独分类、日期汇总和只读结果。原多股票普查新增 **2 个回调测试及 1 个空 DAT 安全分类测试**，总测试从 19 增至 **22 个**。空字节/无法首次 SHA 认证的单只 DAT 只记录为未核验来源，不误当作无行情，仍允许其他已 SHA 核验 DAT 的只读普查；若在读取期间已通过初始 SHA 的 DAT 发生变化，照旧硬性阻断。这些新增代码及 27 项测试**尚未在 Windows 实机验收**，而原 19 项专项确已在 Windows PASS。首选先跑新的 24 与更新的 22 项，之后可运行一次完整的只读九天股票集合对齐；**不启动 241 生产 Apply，不重跑已通过的 823 市场回归**。

## 2026-11-29：首次 46 项 Windows 回归与测试夹具修复

用户在固定提交 `da2bd9fba9a66dccb48193cadbeb4811ce28029d` 运行：`test_census_paid241_nov_native_dat_readonly.py` **22/22 PASS**；`test_reconcile_paid241_native_dat_legacy_stockdays_readonly.py` 运行 **24 项，其中 5 项 ERROR**（第 09–13 项），错误完全一致：测试 fixture `LegacyStockDayTests.fake_state(self, **kwargs)` 被 `unittest.mock` 作为 `S.state_for(root, workspace=workspace)` 的 side effect 调用时，接收到一项位置参数，抛出 `TypeError: ... takes 1 positional argument but 2 were given`。其余 19 个账本专项测试未报错。因 Windows 一行命令已在测试不通过时立即中止，**没有执行任何全量 5,221 DAT 扫描，也没有进行任何数据迁移**。

根因仅为新测试夹具与生产 `market_month_storage.state_for(root, *, workspace)` 函数签名不一致，与旧真实 QMT 账本或 SHA 校验结果无关，不能据此认定用户原旧月数据损坏。最小修复：将模拟函数改为 `fake_state(self, root, *, workspace)`，并断言真实根路径及正式旧账本 workspace 传参正确；保留所有原有 SHA/回执/分钟键校验和生产只读逻辑，不放宽数据门槛。**修正后的 24 项尚待 Windows 实跑**；应先只运行账本专项 24 项，再执行一次真正全量只读核对。已 PASS 的 22 项普查测试和更早 823 项市场回归不必重复。

## 验收顺序

- 新增 `test_market_paid_241_contract_v2.py` 的合成检验（零量额与真实 09:30、异量额、241 格点、240 拒绝、**241 直接重构 48/16/8/4 严格量额守恒和零成交开盘价格保留**、旧 240 同月阻断、241 新月提交与追加、临时日 241 SHA 回执、购买旧文件不变）。
- 回归 `test_market_updater.py`、`test_market_derived_cycles.py`、`test_market_update_dashboard.py`，最后跑 `test_market_*.py` 广泛回归（数量以 Windows 实际发现为准）。
- 在本机另外建立版本隔离的候选快照；确认真实私有 QMT 241 与原购买 241 在相同股票/日期上的字段及标签匹配。原 2026-11 物理 240 不得因单元测试通过就自动被覆盖。

所有新阶段的测试与生产读写结果，严格以固定 Git SHA 下的 Windows 实际日志为准。**此处没有宣称本机 241 的新写入已得到真实验收。**
