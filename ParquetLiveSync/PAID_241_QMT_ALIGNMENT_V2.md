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

## 2026-11-29：全量 5,221 DAT 与 46,929 个旧股票日真实对齐完成，下一阶段六异常与三锚点数值试探

用户 Windows 在固定 SHA `72fd5c23f54589091ff5345ae2ee723165512895` 实测：账本新专项 **24/24 PASS**；仅使用既有 5,221 份本地 `SH/SZ/60` DAT 和九份 ledger-SHA 绑定的私有 240 旧日来源，完成 **46,929 个已接收股票日**的全量只读时间格点交集核对。原物理月 SHA `606a5773f5d2298b1928016d6d599953c4ed6ce9a191feb5586453bcc5bba83d` 与九份日来源 SHA 均在 SDK 扫描前后通过，`legacy_stockdays_without_checked_DAT=0`，并无任何历史下载或市场写入。

逐日精确结论：
- **2026-11-13：旧接受股票日 5,215，精确 241 根为 0，全部 5,215 个都属于 `NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED`。其中 5,209 个是从 10:42 连续保留到 15:00 的严格 169 根后缀；还有 6 个不符合此特定 169 后缀，具体证券/时段尚未定位。**
- **2026-11-16、17、18、19、20、23、24、25：对应旧接受股票日分别为 5,216、5,216、5,215、5,216、5,215、5,212、5,218、5,206，合计 41,714；每个股票日均能在 QMT 本地 DAT 找到精确的独立 09:30+240 收盘网格，共 41,714/41,714 格点通过。**
- 全部 46,929 个旧股票日中，**41,714 个仅时间网格完整（约 88.9%），5,215 个时间网格不完整（约 11.1%）**。此结论不是独立官方 DAY、购买版分钟数值、开盘成交/金额缩放或高周期守恒认证；迁移继续为 `false`。

随后实际新增两类完全只读、仅源代码与合成测试层面阶段：
1. `reconcile_paid241_native_dat_legacy_stockdays_readonly.py` 九日报告增加对 **11/13 不满足 169 根严格后缀的非典型股票**逐一收集最多 12 条非行情价格的原始时钟证据：证券代码、根数、首末分钟、最多六段缺格标签、异常分钟数。新加 **3 项合成测试**（专项由 24 增至 **27**），避免把六例遮蔽在“5,215 不完整”里。
2. `audit_paid241_native_legacy_240_values_readonly.py` 单独从原 SHA 绑定的 **11/16–25 八份 legacy 240 日文件**流式提取仅三只历史校准锚点 `600000.SH / 000001.SZ / 688001.SH`，SDK 仅在现有 QMT DAT 本地读三只八日原生 241，做来源文件 SHA 前后检查。随后仅 **在内存中**使用已经存在的 `S._fold_241_day` 规则，将真实 09:30 若有交易量额折入 09:31，产生单纯用于比较的 **240 END-interval 视图**；将六个 OHLCVA 字段对比旧 240 每分钟的**不一致计数**，不打印行情价格和原始数值，不修改任一行情或账本。不匹配只报告差异，绝不自动覆盖。即使诊断字段全部接近，也**不**证明独立官方日线、购买版 241 数据口径已校准，更不授权将折叠 240 作为物理 241 写入。
3. 新增 `test_audit_paid241_native_legacy_240_values_readonly.py` **14 项合成测试**：原生 09:30 已成交折叠守恒、09:30 空成交占位、字段单分钟差异与价量输出屏蔽、169 根未通过、原旧月 SHA/日回执、DAT 读前后 SHA、SDK 错误和 CLI 隐私输出。**以上新增 27 + 14 两套用例尚待用户 Windows 实跑**；之前在 `72fd5c2` 的 24/24 实测只覆盖了旧版本 24 项。现不进行独立官方 DAY 校验或生产 Apply。

后续应先运行这两套 **41 项专项测试**，再跑一次全量只读 ledger/DAT 核对获取六个例外的具体时钟形状，并运行三锚点八日数值差异试探。扫描与比对有源文件 SHA 前后守护，任何输出均标记来源/数值未认证。**不修改旧 240 物理月，不补造 11/13 缺失的 09:30–10:41，不下载历史，不切换任务。**

## 2026-11-29：41 项下一阶段专项首测与输出断言修复

用户 Windows 在固定提交 `16eb47179193ccaa4b32c63c43cbe16883c428bd` 运行：九日原生 DAT/旧 240 股票日核对专项 **27/27 PASS**。三锚点、八日期的数值审计新专项 **14 项中 13 项通过、1 项失败**，第 13 项的合成报告内容显示 24 个锚点股票日内存折算的六字段差异计数全是 0，但失败来自测试夹具的 `self.assertNotIn('"open":', records[0])`。实际上输出 `"per_field_mismatched_minute_bars":{"open":0,...}` 代表 *open 字段不一致分钟数为 0*，并非泄露原始市场开盘价，也不是现实八日行情实测；该日志仍是合成单元测试输出。原 PowerShell 命令在测试门失败时立即中止，**没有重新跑 5,221 全量 DAT，也没有执行三只八日真实文件数值比对**。

修复不改变生产程序，也不删除统计字段，而是将 `test_13` 改为对公开报告逐层执行**严格列名白名单**和预期类型断言：唯一允许的日期/股票身份；每股仅允许状态、折叠类别、两个根数、六字段**整数不一致分钟数**、以及显式的官方日线/购买版未核准标记。包含 `open/high/low/close/volume/amount` 的差异计数键是合法的；额外的原始价格、成交量、数据列、整行明细等字段将直接导致测试不通过。共仍是 **14 项**，修改后的测试尚待 Windows 重跑。此前 **27/27 真实专项已通过，不需重复**。

下一步：先只运行修正后的 14 项合成测试，通过后才执行两项真实只读分析——(a) 再次 5,221 DAT/46,929 旧股票日核对，输出 **11/13 六个非典型股票日**的具体分钟缺口；(b) 对 SHA 锁定的正式旧日文件，实测三只锚点、11/16–25 八天的 241→240 *内存折叠诊断*。若报告有差异，仅作为本地口径差异，仍需独立官方 DAY、购买版原生 241 证据及高周期守恒，**不允许应用迁移**。

## 2026-11-29：原生 QMT 241 与旧 240 数值审计确证成交量差异，新增比例诊断与可控 API 补源

用户 Windows 在固定 SHA `92a34ffb014b031b02947dd382fed82accf334ee` 实测：
- 原三锚点八日测试 **14/14 PASS**；第二次全量原生 DAT 5,221 + 旧 240 的 46,929 已收股票日只读 SHA 对账完成，原月和九份日源验证前后一致。11/16–25 共 41,714 股票日仅格点 241 完整；11/13 共 5,215 全不完整，**不存在随机内段缺口**。具体缺口：5,209 只缺 **09:30–10:41**（169 根后缀），`000972.SZ / 300237.SZ / 601326.SH / 688053.SH` 四只缺 **09:30–11:22**（剩 128 根），`002623.SZ / 688827.SH` 两只缺 **09:30–10:46**（剩 164 根）。六例全部是另外两种严格连续后缀，不是无规律离散缺格。
- 三锚点 `600000.SH,000001.SZ,688001.SH`、八日 **24 个实际股票日**的原生 241→旧 240 **内存折叠**对比：**OHLC 四字段和 `amount` 每分钟不一致数均为 0**；仅 `volume` 每个股票日有 238 或 239 根不一致。不能仅凭差异计数猜测倍率；此结果说明必要的是成交通量数值单位诊断，不应为了这 238/239 根差异就重下所有 41,714 个已经有完整格点的 DAT，也不应直接重写它们。
- 用户新的明确指令：**“有问题重新从 QMT 的 api 取数据”**。官方 `xtdata.download_history_data(stock_code, period, start_time, end_time, incrementally)` 是同步历史补充接口，**可能修改已运行 QMT 客户端自行管理的本地 DAT 缓存**，并且该方法没有可依赖的 `data_dir` 参数。不能承诺“调用下载历史、但是原 DAT 不变”；对旧 DAT 的预镜像备份与新候选隔离是两件独立的工作。官方 `get_market_data_ex` 和 `get_local_data(data_dir=...)` 只是 SDK 数据读取，不能将两个同一 QMT 后端的返回相等当作独立供应商认证。

当前新增的**代码**（尚未 Windows 实测）：
1. `audit_paid241_native_legacy_240_values_readonly.py` 增加 `volume_scale_probe`：对每个三锚点/日的已折叠 240 根比较 `旧240 volume = 原生241折叠volume × 候选factor`。仅尝试固定白名单 `0.0001/0.001/0.01/0.1/1/10/100/1000/10000`，至少 100 根非零同在、96% 以上拟合、相比第二名提高 15%、零成交位置一致；若任一条件失败则不能推出单一倍率。只输出候选因子与整数命中/差异根数，无任何行情价格或实际成交量；明确 `ratio_hypothesis_not_source_certification=true`，不触碰 `B._calibration` 和历史已 SHA 锁定的缩放系数，不重写旧库。现有 14 项测试增强 nested JSON 白名单，并新加 **6 个**成交量倍数、混合规则及无效输入测试，合计 **20 项**。
2. `qmt_paid241_nov13_api_refetch_guarded.py` 为新的**可选、受控 QMT API 重取工具**：时间范围硬限制到 `2026-11-13`，股票只在既有三锚点加六个已核对异常股票的九只固定白名单内，每次最多三只；无 `--download` 时仅检查 DAT 路径/大小/SHA 而不调用 SDK。真实 API 补源需同时传入 `--download --allow-qmt-cache-mutation`，先将所有本轮相关原始 DAT 做独占创建的带 SHA **私有预镜像备份**，任何备份同名存在或源发生变化即拒绝重试，不自动恢复正在由 QMT 终端使用的 DAT。
3. 重取调用 `xtdata.download_history_data(code,period="1m",start_time="20261113",end_time="20261113",incrementally=False)`，再分别通过 `xtdata.get_market_data_ex` 与明确传入原 `data_dir` 的 `xtdata.get_local_data` 核查原生分钟数据。只有两个 QMT 视图均实际覆盖 **241 个原生独立分钟标签**、对应每根 OHLCVA 六字段在严格浮点容差内一致、QMT 本地 DAT 的 SHA 身份变化与格点证明相符，才把**原始 API 结果**存入私有 `work/qmt_paid241_nov13_api_refetch/candidates/` SHA 标记 JSONL。没有 241 只报告未补足，不伪造开盘 72/77/113 根，也不自动加入购买版 241 数据。QMT 不支持 `incrementally=False` 则硬停，绝不默默退回不受控历史下载。不会写正式 Parquet/H5 或原购买文件；**QMT 原本 DAT 因获准 API 下载可能被修改**，备份保留在私有 workspace，不对全 QMT 缓存目录做未证实的“完全不变”承诺。
4. 新增 `test_qmt_paid241_nov13_api_refetch_guarded.py` **16 项**合成测试，覆盖明确授权/白名单/路径防护、预镜像、仅补缺、重复拒绝、API 与指定 DAT 双回读的完整格点/值门槛、API 一侧完整但另一侧缺失、来源 SHA 没变却声称突然完整等情况。所有失败都只返回固定错误类别，不打印原行情值、SDK 内部任意文件路径或敏感供应商错误。两套新增/扩展 **20+16=36 项专项测试尚未 Windows 验收**。即使全 PASS，生产旧 240→241 仍完全禁用。

**建议下一次 Windows 执行顺序**：精确切 SHA，先测试两套 36 项；通过后先运行三锚点八日 `volume_scale_probe` 真实倍率诊断，再针对 11/13 三只锚点运行默认非下载的 guarded preflight，然后（用户已授权）运行有明确缓存变更参数的 QMT API 历史重取尝试。保留 JSONL 私有候选及 DAT 预镜像；若仍只有 169 根则明确指出 QMT 服务器当前不补出前段，停止扩大下载。绝不以这些检查替代官方日线对账、完整购买源月认证、高周期守恒和正式迁移安全审批。

## 2026-11-29：受控 API 补源专项 Windows 首测，发现重复下载防护缺口并修复

用户 Windows 在提交 `47e450edf2c7a93145b2f09230ff3138e20aafe7` 的一行命令中：
- 新增 `volume_scale_probe` 诊断的 **20/20 项测试 PASS**。**未执行真实倍率诊断**，因此不能据此推断 `volume` 应乘 100 或其他倍数。
- API 补源专项运行 **17 项**（其中实际预期仅 16 项；`QMTNov13RefetchTests.tested()` 因以 `test` 开头被 unittest 自动误发现，产生 `DeprecationWarning`）；只有 `test_07_existing_backup_blocks_repeat_download` 失败，其余均通过。根因是程序按**当前原 DAT SHA**取名预镜像，第一次 SDK 模拟下载改变 DAT SHA 后，第二次执行反而生成新 SHA 名字的第二份备份，未识别同一股票已经开展补源。这个缺陷影响**失败重试/证据链安全性**，必须修复；不能因为原 DAT 自身有了新 SHA 就认可重复下载。
- Windows 命令在测试门失败处停止，因此**真实 QMT API 历史下载没有执行**；未写正式行情或旧 DAT（仅测试在隔离临时目录模拟 DAT 变化）。之前 5,221 DAT/46,929 旧股票日的全量结果未改变。

代码最小修复：`snapshot_original` 在创建新预镜像前，强制检查该股票的私有预镜像目录 **必须为空**，不管文件叫什么、原 DAT 是否换了 SHA、是否仅留有中断的 `.part`。已有任何证据文件均返回 `REFETCH_BACKUP_EXISTS_REVIEW_REQUIRED`，阻断本轮任何 QMT API 下载；不自动覆盖、删除或恢复备份。此限制保留完整的原始证据，后续需人工复核，再用独立 workspace 重新安排受控尝试。测试方法改名为 `run_checked`，避免被 unittest 错识别为测试；新增加 **2 项**固定新/旧不同 SHA 和中断备份残留的回归测试。当前 API 专项为 **18 项（真正命名 test_... 的方法）**，新修复**尚未在用户 Windows 真实跑过**。已 PASS 的成交量倍率 20 项不用重跑。

下一步：精准固定最新 Git SHA，运行 API 专项 **18/18**，通过后才能读取原旧 240 与 QMT 原生 241 的**真实倍率假设**，最后在明确承认 QMT DAT 缓存可能变化的前提下，对三只锚点的 11/13 启动一次严格限定的历史重取。下载前必须备份，下载后需要两个 SDK 视图 241 时钟和全部六字段一致才能产生**隔离的 SHA JSONL 候选**，不得写入正式月库、不得伪造原 DAT 缺失开盘数据，更不能据此自动批准购买版 241 数据口径。

## 2026-11-29：三锚点 11/13 历史 QMT API 补源 3/3 全成功；100× 倍率实证，新增三 SHA 私有证据再核

用户在固定 SHA `9ccf4da9f938af2c597f37d2669afba1362d4d7c` 的 Windows 真实测试与补源结果：
- API 补源专项 **18/18 PASS**。旧 240 vs 原生 241 三锚点、八日 `volume_scale_probe` 共 **24/24 个真实股票日**都独立给出 `candidate_factor=100`、`HIGH_FIT_WHITELISTED_RATIO_DIAGNOSTIC_ONLY`，共 **5,728/5,728** 个非零分钟配对倍率 100 后相符，所有 24×240 分钟（包含零成交时段）`scaled_mismatched_240_minute_count=0`，全部 24 个股票日 OHLC 四字段和 amount 原本匹配，差异仅在 100× volume。它是**原生 241 经集合竞价折叠为旧 240 视图的历史本地口径对比**，**不是**独立购买版原生 241 来源或独立官方 DAY 校验；不得为了此差异再下载已完整的 41,714 股票日，也不得把旧 240 倍率转换后的数据冒充独立 241。
- 三只锚点 `600000.SH, 000001.SZ, 688001.SH` 的 **2026-11-13 历史下载真实执行成功**。三者下载前 DAT SHA 均已分别备份；QMT API 下载后各原 DAT SHA 均改变；`get_market_data_ex` 与从原指定 DAT 目录的 `get_local_data` **每个都得 241 根独立 09:30–15:00，逐根六字段相符**；各自生成一份 SHA 固定的私有原生 241 JSONL 候选。未修改正式 Parquet/H5、旧月文件或已购行情；QMT 本地 DAT 已实际因下载改变，不能再声称该缓存保持原样。
- 用户真实 SHA 证据：
  * `600000.SH`: 原 DAT `225b23737911075d32d123f88fd87851a8cb6e80b9c0ef74bcece370ae9ca9ca`；新 DAT `b060ad1e737fcdd398347416ee6171f5a3e17651b76cc2c826678f7c44473c9d`；候选 JSONL `3dab02bfabfa1c39ee67f82a0b96ee7861e99613cfd3026440436e4ff9548e86`。
  * `000001.SZ`: 原 DAT `4f77755aa333bb2df8f03bd0ab9e65302c46bf383b5065ba42ebb74c652e1176`；新 DAT `077d2f38d8dfc15c7f67fd4aa6ce04e147a238a5a9808cf0fb4846544cf6be49`；候选 JSONL `0fb7f52fa343b457ac96ccc5c6e6095dc31eb56c34e91da3f174e8591b439263`。
  * `688001.SH`: 原 DAT `0c0d55b5c3613368610fd0baf58166f848aba9b5d8fd4062ea94e34387174c8a`；新 DAT `e280baea6c498ef1f2740486ac37adbafe695a9b67b17fcc84c429ed8eb682b4`；候选 JSONL `1ca4ca5fec3265213ed69fcb7feca883820bcd87bb4ab10ff2ff396c7d3b0c1c`。
- 上述三组 SHA 来自用户本地**执行时**日志，而非 GitHub 仓库中生产行情；后续复核如果 QMT 后台又改了 DAT，必须按拒绝状态处理，不能自动换 SHA 放行。

本阶段在原 Draft PR 中新增 `verify_qmt_paid241_nov13_private_candidate_readonly.py`：仅只读校验用户提供的 **原 DAT 备份 SHA + 新 DAT SHA + 私有 JSONL 候选 SHA**，检查完整 241 网格、候选每根六字段与指定 `get_local_data` 一致及文件前后 SHA 不漂移；只输出验证计数、SHA、状态，不打印原行情数值、不再次调用历史下载。新增 **12 项合成测试**，覆盖不同文件/证据 SHA、候选中途篡改、非法字段、来源 DAT 再改变、241 vs 169、零成交配对、SDK 回读变化与退出不泄漏路径。已编写，尚待 Windows 实测。

原 `qmt_paid241_nov13_api_refetch_guarded.py` 已允许 11/13 **已确认的另外六只严格截断股票**（先前 5,209 常见 169 后缀之外的六只），并仍严格限定每批 ≤3、每只原 DAT 必先 SHA 备份、任何已有同股票备份拒绝再次执行，默认无 `--download` 只预检。原 refetch 测试由 18 增至 **20 项**，新加将六只分为**两组各三只**连续运行、各产生独立备份/候选、对同一批再下载拒绝的合成用例。新增 12 + 扩展 20 合计 **32 项尚未在 Windows 实测**。已成功的三锚点不应重复下载，下一阶段只允许先通过这 32 项测试、再重新验证前述三组 SHA 及已缓存的原生 241 候选，最后再以受控批次试探六个确定存在前缀缺失的股票；如 6/6 都成功，再考虑 **另 5,209 股票日**在遗留 ledger-SHA+每股原 DAT 证据授权的批量补源机制。不能依赖简单更换目录或跳过已有备份来重新下载三只锚点。所有官方 DAY、购买源 241 数值、整月、迁移认证仍为 `false`。

## 2026-11-29：六只特殊缺口股票 6/6 完成，启动 5,206 个常规缺口的三只一批账本绑定试跑

用户 Windows 固定 SHA `782f571fc80745f02ec6f3caeb819ebf55a7c219` 的实际执行结果：三重 SHA 私有候选专项 **12/12 PASS**；受控 API 补源专项 **20/20 PASS**；先前 QMT 11 月 13 日三只锚点 **3/3 重新只读校验成功**，旧 DAT 预镜像、新 DAT、原生 241 候选三份 SHA 与完整 241 根全部六字段一致。随后两批各 3 只特殊前缀截断股票成功调用用户授权的 QMT 历史 API：`000972.SZ`、`002623.SZ`、`300237.SZ` 首批 **3/3**，`601326.SH`、`688053.SH`、`688827.SH` 次批 **3/3**；六只从不足 241 恢复到 **API 和物理指定 DAT 都 241 根**，两路径每根 OHLCVA 一致；旧 DAT 均完整留存下载前带 SHA 备份、新 DAT SHA 改变，并产生独立 SHA 私有 JSONL 候选。两批未修改旧月正式 Parquet/H5。至此原 11/13 **5,215** 个不完整股票日里已成功恢复 **9**，仍余 **5,206** 个（此前调查全部属于 169 根连续后缀）。

本轮已直接新增 **`qmt_paid241_nov13_ledger_batch_guarded.py`**（代码提交到本 PR，但尚未在 Windows 运行）：
- 从已有只读 `R._load_ledger` 和 `R._stock_keys` 验证 2026-11 原物理月 SHA 强制固定为 `606a5773f5d2298b1928016d6d599953c4ed6ce9a191feb5586453bcc5bba83d`，且原 11/13 日 **5,215** 个获准旧 240 股票日全部在原 SHA receipt 和 Parquet 的 240 根唯一分钟标签约束下成立；重新校验原 9 日日源和旧月 SHA。
- 从真实旧账本**确定性选下一批 1–3 只**，排除已经恢复的原三锚点与六只特殊股票，并逐股检查 DAT 的 SHA、严格 **10:42–15:00 169 根后缀、缺 09:30–10:41 的 72 根**，跳过当前已经物理完备 241 的股票。原 DAT 目录和证据私有区物理路径隔离。凡已有先前备份但 DAT 仍不完整的股票均中止并要求人工审核，绝不自动删除补源证据后重试。
- 默认只读计划，不调用 `download_history_data`。只有参数 `--download --allow-qmt-cache-mutation` **同时**提交才进入小批量 API 下载；所有选择的股票先锁定原 DAT 的 SHA，核心下载器开始前**再次核验与计划 SHA 完全相同**。因此不允许 QMT 终端在计划与执行间换数据；原 QMT DAT 可能被官方历史下载实际修改，必须先保留每只独占创建的原始 DAT SHA 预镜像。
- 原有 API 核心经最小改造可接受由可信账本调用方传来的**一次性选定白名单**，但**原命令行直接调用仍固定在此前九只股票**；每批≤3、真实独立原生 09:30–15:00 241 根、`get_market_data_ex` 与指定 `get_local_data` 全六字段互校、DAT 物理 SHA 有真实变化、备份不覆盖、候选仅写私有 SHA JSONL 等既有门槛均保留。API 返回少于 3/3 完备即硬失败、停止，不自动下下一批；旧月和原九日源 SHA 在下载后再次核对。私有候选**不等于**独立官方日线、购买版 241 和正式新月可写认证。
- 新增 **20 项账本三只一批合成测试**，覆盖原月/5215 股票键的 SHA 绑定、确定性选股与跳过已恢复、前缀网格、备份重试禁令、1..3 规模限制、两级授权、真实 API 核心仅收所选股票、下载部分成功强制停、旧月 SHA 漂移和 CLI SDK 错误脱敏。原 API 核心测试再新增 **2 项**“计划→执行的原 DAT SHA 发生变化，禁止下载 / SHA 一致才允许”安全测试，由 20 增至 **22**。**本轮新增/扩展共 42 项测试尚待用户 Windows 实测**，不应从提交状态推断通过。

**下一轮 Windows 安全顺序**：只跑 ledger-batch 20 + API-core 22（共 42 项），PASS 后先运行新账本脚本**默认无下载**的下一批 3 只计划，检查被选原股票身份与 169 根真实证据；之后才使用用户已授权的双开关对这 3 只进行一次真实历史补源试跑。如果三只都成功，再开发跨进程可持久化的批次审计和严格续跑队列；不能从 9/9 成功直接跳到 5,206 只无审查大下载。PR 继续 Draft，不用 GitHub Actions、不自动迁移正式 240 月库。

## 验收顺序

- 新增 `test_market_paid_241_contract_v2.py` 的合成检验（零量额与真实 09:30、异量额、241 格点、240 拒绝、**241 直接重构 48/16/8/4 严格量额守恒和零成交开盘价格保留**、旧 240 同月阻断、241 新月提交与追加、临时日 241 SHA 回执、购买旧文件不变）。
- 回归 `test_market_updater.py`、`test_market_derived_cycles.py`、`test_market_update_dashboard.py`，最后跑 `test_market_*.py` 广泛回归（数量以 Windows 实际发现为准）。
- 在本机另外建立版本隔离的候选快照；确认真实私有 QMT 241 与原购买 241 在相同股票/日期上的字段及标签匹配。原 2026-11 物理 240 不得因单元测试通过就自动被覆盖。

所有新阶段的测试与生产读写结果，严格以固定 Git SHA 下的 Windows 实际日志为准。**此处没有宣称本机 241 的新写入已得到真实验收。**


## 2026-11-29：真实 42/42 PASS、下一批 3/3 完成；本机 D:\ChatGPT 工作空间禁止根层级辅助目录

用户本机在 SHA \`7274b0410542cea68c1917eca4820afb136f382b\` 实测账本批次专项 **20/20 PASS**，核心 API 补源专项 **22/22 PASS**。从实际 5,215 个被旧账本接纳的 11/13 股票日中，筛选了 \`000002.SZ\`、\`000006.SZ\`、\`000007.SZ\` 作为下一批严格 169 后缀；三个真实 API 历史重取均得到原生完整 241 根，QMT API 和指定 DAT 双回读逐根六字段一致，旧 DAT SHA 更新、原备份 SHA 在项目内私有空间保留、每只独立候选 SHA JSONL 已产生，旧物理 240 月 SHA 未改变。累计实际试点恢复 **12 / 5,215**（余 **5,203**），仍没有独立官方 DAY/购买源 241 语义认证，也没有正式月库迁移。

**新的最高优先级 Windows 路径约束**：任何下一阶段临时目录、历史回填备份、独立 Git worktree、下载文件、脚本缓存、测试目录必须位于其拥有项目（本项目 \`D:\ChatGPT\AStockDataTools\worktrees\` 或 \`D:\ChatGPT\AStockDataTools\ParquetLiveSync\work\`）中，绝不能再直接生成 \`D:\ChatGPT\AStockDataTools-*\` 兄弟目录。遵守根目录 \`AGENTS.md\`。原 A460 已完成 22 个注册工作树迁移，其他明确列出的 16 个遗留辅助目录由 AStockResearchLab A461 的定向、安全项目内搬迁工具处理；移动用户真实 Windows 目录与 GitHub 文档提交不同，必须有本机执行回执才能报告本地已整理完成。禁止为了清目录删除源备份、DAT 或购买行情。


## 2026-11-29：修正目录整理的项目归属（只在 AStockDataTools）

用户明确指出：本轮会话是行情项目 \`CrazyA1ice/AStockDataTools\`，不能因为本机 \`D:\ChatGPT\` 根目录有附属文件夹，就切换到 \`AStockResearchLab\` 等其他项目继续研发或要求执行它们的命令。此前跨项目整理偏离本轮范围，**不再执行或推进其他项目的清理任务**。之前发生在其他项目独立功能分支上的提交不是本行情项目的修复，未合并其它主分支。

本行情仓库新增 \`tools/rehome_astockdatatools_root_siblings.py\`，目标**仅四个**来自本机先前 A460 只读回执、确切命名的 \`AStockDataTools-*\` 根目录遗留辅助文件夹：
\`AStockDataTools-ManualBackup\`、\`AStockDataTools-PR243-rollback-20261125\`、\`AStockDataTools-ScheduleBackup\`、\`AStockDataTools-UntrackedBackup\`。
原先 Git-registered 外部工作树已被 A460 跨项目本机整理回执确认为移动，本轮不再尝试处理那 22 个已移的目录，尤其不动其他项目。

该新脚本的默认执行是完全只读 \`--root D:\ChatGPT\` 的预检，并且**仅在本机另行指定 \`--apply\` 后**才移动原始目录；工作树用 Git 的 \`worktree move\` 而非裸移动，自包含私有备份/独立仓库按同盘目录改名迁入 \`D:\ChatGPT\AStockDataTools\.local\root-siblings\<原目录名>\`，全部检查来源 Git 注册、链接/联接点、目录碰撞和内容树 SHA 前后相等，保留 Git HEAD、不删除备份、不覆盖、不处理未知新目录。禁止迁移包含嵌套 \`.git\` 指针的目录以免破坏未知 Git 归属。私有 \`.git/info/exclude\` 更新仅作用于 AStockDataTools 主库，用以忽略项目内部 \`/.local/\` 和 \`/worktrees/\`；\`.gitignore\` 分支规则同步更新。报告中明确 \`root_remaining_known_siblings\` 与 \`unclassified_root_siblings_not_touched\`。

新增 **16 项合成 Git 目录搬迁安全测试**，专测原备份内容保留、两步执行、已知四目录归属、其他项目完全不动、注册工作树、独立仓库、SHA 和碰撞、链接、重复执行、脱敏、嵌套 Git 等。**代码已在 GitHub 本分支提交，仍待真实 Windows 主机运行测试和独立命令执行；不应声称根目录已经清理完毕。**

行情主线仍为 11/13 QMT 原生 241 补源：用户上一批本机实测 20+22=42/42 PASS，继九只已修复之后，\`000002.SZ\`、\`000006.SZ\`、\`000007.SZ\` 三只继续 3/3 成功，累计 **12 / 5,215**（余 **5,203**）；生产月库不写、独立日线/购入 241 校验尚未通过、PR 继续 Draft。


## 2026-11-29：用户 Windows 本机根目录 4/4 实际迁移成功，回到原生 QMT 241 恢复证据索引

用户已在固定 SHA \`ad528e9c40d82ec0ec84d4512fa6536d423b9e4c\` 的项目内工作树上实际完成：本项目 \`test_rehome_astockdatatools_root_siblings.py\` 合成 **16/16 PASS**；先运行只读预检，看到明确四个 \`AStockDataTools-*\` 辅助目录，然后 **4/4 全部从 \`D:\ChatGPT\` 根层迁入 \`D:\ChatGPT\AStockDataTools\.local\root-siblings\`**，移动前后每个文件数、字节数和树 SHA-256 完全相同；最终只读复检为 \`root_remaining_known_siblings=[]\`、\`unclassified_root_siblings_not_touched=[]\`、\`already_moved\` 包含全部 4 个，\`deleted_files=0\`、\`unrelated_projects_touched=false\`、\`market_dat_or_legacy_month_written=false\`。**AStockDataTools 这组四个根目录整理工作已在用户 Windows 实机完成**，不要再次跨项目扩大清理范围。

行情主线继续：此前 QMT 11 月 13 日补源前三锚点 3/3、六只特殊 6/6、账本下一批三只 \`000002.SZ\`、\`000006.SZ\`、\`000007.SZ\` 3/3 全部真实恢复，累计 **12/5,215**，剩余 5,203 不完整股票日；上一批 42/42 Windows 合成安全测试 PASS，正式 Parquet/H5 一直未授权修改。

**本轮 GitHub 新增恢复证据的基础能力（尚待 Windows 运行）**：
- 修复 \`verify_qmt_paid241_nov13_private_candidate_readonly.verify(..., allowlist=...)\`，保留独立 CLI 默认仅九只安全白名单，允许**先由独立的 2026-11 旧月 ledger SHA 和 5,215 个旧 240 股票日身份验证后**，为批量恢复的 \`000002.SZ\`、\`000006.SZ\`、\`000007.SZ\` 以及后续普通股票指定只读单股白名单进行 SHA/241 六字段复核，禁止借此放开历史下载入口。
- 新增 \`qmt_paid241_nov13_private_recovery_index.py\`，默认只读，严格使用原月 SHA 绑定的旧账本做身份集合检查；在当前**项目内私有** \`qmt_paid241_nov13_api_refetch\` 目录中枚举真正存在的原 DAT 唯一 SHA 预镜像、单个 SHA 绑定的 241 JSONL 私有候选、当前物理 QMT DAT，并对每股用 \`V.verify\` 复核完整 241 网格与六字段。发生遗失/重复备份、候选 SHA 错误、非法股票、物理 DAT 已改变且与候选不一致、旧账本被改写时立即拒绝；不碰原 DAT 备份及正式行情库。
- 默认只打印恢复索引，不写任何文件、不下载 QMT 历史。可选 \`--write-index\` 仅在**私有 \`work/recovery-index\`** 下独占创建一份内容 SHA 标记 JSON 回执，禁止覆盖；绝不把所有原始 OHLCVA 数据写到 GitHub。需明确说明此索引是当时**当前 DAT ↔ 私有候选**的 SHA 值认证，**不能自动声称当前 DAT SHA 等于当初两路径 QMT API 下载后的 SHA**，更不能声称获得官方 DAY/购买源 241 认证。
- 扩展 triple-SHA 测试新增 **1 项**（现 13）；新增私有索引的 **20 项**合成测试，覆盖只读默认、ledger 身份约束、原 DAT/候选/备份缺失或污染、文件名 SHA 对账、复跑拒绝覆盖、连接点、错误脱敏和新股票正常授权。**21 项新测试仅提交，尚待 Windows 实测**；上一轮已运行的 42 项不可冒充此次新测试通过。

正式 240→241 切换仍为 \`false\`，PR #297 保持 Open Draft，无 GitHub Actions，未自动启动下一组 QMT 历史下载。


## 2026-11-29：12/12 私有恢复索引 Windows 只读实测，新增中断隔离与项目内 SHA 检查点

用户 Windows 在固定 SHA \`00cfd7fc62ceaf335608c07efad0219bf5e9fba4\` 上实际通过三重 SHA 复核 **13/13** 和私有恢复索引专项 **20/20**，总计 **33/33 合成测试 PASS**；随后连接 QMT 本地 \`xtdata\`，从原 \`606a5773f5d2298b1928016d6d599953c4ed6ce9a191feb5586453bcc5bba83d\` 的旧月、5,215 旧股票日账本中真实只读重核 **12/12** 私有补源股票日，每一份 DAT preimage SHA、候选 JSONL SHA、当前物理 DAT 241 网格和六字段均通过。实测 \`recovered_private_stockdays=12\`、\`remaining_original_stockdays_by_count_only=5203\`、\`QMT_history_download_called=false\`、\`QMT_cache_modified_by_this_process=false\`、\`market_files_written=false\`，尚未写持久索引、也没有调用新的历史下载。注意索引显示 \`current_cache_not_original_log_sha_pinned=true\`：只证明**当前** QMT DAT 与私有候选，非历史 API 回执 SHA 再验证，亦非独立官方 DAY 或购买版 241 认证。

新 GitHub 代码：\`qmt_paid241_nov13_resume_audit_readonly.py\`，在**项目内既有私有目录**上默认只读地复核旧月账本 + 私有备份目录 + 候选 + 当前 DAT。对于备份存在但候选不完整、DAT 被改变、SDK 报错等**已尝试股票**，仅输出 \`isolated_for_manual_review\` 和异常代码，**始终排除后续可选下载集合，绝不删除备份、自动重下载或从 169 合成缺失的 72 根**。其他未尝试的股票最多扫描 250 个（默认 100），以严格 SHA+169 后缀时钟检查寻找下一批最多三只；检查点仅是受控批次的**当前只读候选计划**。存在任何隔离异常时 \`next_batch_ready_for_separate_authorization=false\`，即使别的三只可选也不会自动放行。缺少原私有备份但 DAT 恰好已 241 的股票属于 \`already_exact_241_no_private_provenance_skipped\`，不是已认证恢复。

可选 \`--save-checkpoint\` 只会在 \`D:\ChatGPT\AStockDataTools\ParquetLiveSync\work\qmt_paid241_nov13_api_refetch\batch-plans\` 独占创建内容 SHA 固定的 JSON，文件 SHA 前后校验、已存在则拒绝覆盖；**不允许**把该目录写在 \`D:\ChatGPT\` 根、其他项目，或让回执自称下载、写入市场文件。可选 \`--check-checkpoint <文件名>\` 只复验原 SHA 和内容安全标记，返回 \`original_DAT_plan_freshness_recheck_required=true\`，**不是新的下载授权，也不能绕过下一次 API SDK 所需的原 DAT SHA 和月账本 SHA 复查**。本工具没有 \`--download\` 开关，没有调用 \`download_history_data\`，不能执行 QMT 下载或修改正式 240 月库。

新增 **22 项合成测试**，覆盖默认绝对只读、真实原账本约束、严格跳过原九只和已有私有备份股票、逐股单独隔离异常、不泄漏私有路径、可选三只、扫描限制、候选孤儿拒绝、保存前后 SHA、独占创建、目录跨项目禁止、回执不可能代表下载授权、检查点字节漂移和目录链接等。**截至 GitHub 提交时，这 22 项尚未在用户 Windows 执行**；不能把旧 33 项测试或 12 只恢复的用户实测结果当成这 22 项新测试已过。

下一步只运行该新模块 **22 项测试 + 完整只读审计**，观察 \`verified_recovered_count=12\`、\`isolated_for_manual_review_count=0\` 与仅三只下一批清单；如确认输出无异常，可以另行显式生成项目内不可覆盖的检查点，之后再审查后续三只受控 SDK 下载策略。禁止自动或大规模启动剩余 5,203 只的历史下载。


## 2026-11-29：真实 55/55 验收、12/12 原生 241 核对、SHA 检查点落盘；新增旧检查点现场新鲜度审计

用户 Windows 实机固定 SHA \`26b1c4d96c105bb896924a8ab92c1c902f4fdd78\` 本轮输出：
- 三重 SHA/候选 13/13、恢复索引 20/20、断点隔离审计 22/22，**55/55 合成测试 PASS**；
- 2026-11-13 原 5,215 股票日 SHA 账本再次验证，之前恢复的 **12 只完整 241 根 DAT ↔ 私有候选均复核通过**，异常隔离 0、QMT 历史下载 0；
- 下一批严格 169 根 suffix、少 09:30–10:41 72 根：\`000008.SZ\` DAT SHA \`3e7a9f2e9cb43a8bb516fce535310a83ed9e91f9f530dde234a084b815b568fb\`、\`000009.SZ\` SHA \`e6a1ad2f84e453448e19eef91163ec96bd34d2492659d7f354c3503144c0576d\`、\`000010.SZ\` SHA \`16e278c0592ec6a0847671acd9a63a3671cbd7bc8a8031b417d28c0ada3039f5\`。这些 SHA 是当时实测的当前 DAT，不是永久不变的许可。
- 在本项目私有目录 \`D:\ChatGPT\AStockDataTools\ParquetLiveSync\work\qmt_paid241_nov13_api_refetch\batch-plans\` **独占创建** \`nov13-resume-32297cdfbf8e87474aa0ab45454240cde4087953d20b40fd85f374f1839e88d2.json\`，文件 SHA \`32297cdfbf8e87474aa0ab45454240cde4087953d20b40fd85f374f1839e88d2\`，二次字节复核成功，\`original_DAT_plan_freshness_recheck_required=true\`。旧实盘 240 月 SHA \`606a5773f5d2298b1928016d6d599953c4ed6ce9a191feb5586453bcc5bba83d\` 未变化；\`market_files_written=false\`、\`QMT_cache_modified_by_this_process=false\`。累计 12/5,215，余 **5,203** 原账本股票日需要补证（这是数量差，不代表均可下载或实际都为169 suffix）。

**本轮新增而未在 Windows 实测（仅 GitHub 提交、静态审查）：**
- \`qmt_paid241_nov13_resume_audit_readonly.py\` 新增 \`verify_checkpoint_fresh(...)\` 和 CLI \`--verify-checkpoint-fresh <原文件名>\`。首先用 \`check_checkpoint\` SHA 验证以前独占写的原回执，再复读并验证字节，调用**全新独立只读现场审计**（原 SHA-pin 月账本、全部备份及候选、当前物理 241 DAT、下一批严格 169 DAT SHA）；必须完整 JSON 逐字段与原回执相等且 3/3 选择、异常隔离为0，才给出 \`PRIVATE_CHECKPOINT_MATCHES_FRESH_READONLY_AUDIT\`。任何 DAT 变化、异常股票、候选 SHA 变化、旧月账本漂移、短缺候选或检查点损坏均硬失败，不修改旧回执。
- 原 \`--check-checkpoint\` **只验文件内容**，照旧标记未复核新鲜度；新的 \`--verify-checkpoint-fresh\` **只做实时只读审计**，会标注 \`freshness_is_instantaneous_not_download_authorization=true\`。两者均无法作为 QMT 下载授权，之后独立 API 下载仍要求双重命令开关与现时 DAT SHA pin、原旧账本复核和 preimage 独占保护。
- 断点测试增加 **11 项**，从 22 增至 33；总专项 **13+20+33=66** 计划在用户 Windows 实测。新增覆盖完全匹配、DAT SHA 漂移、已恢复候选 SHA 漂移、失败隔离、旧月 SHA 拒绝、扫描上限不匹配、未选满三只时不可宣称就绪、旧文件篡改、无文件写入、CLI 路由与**禁止历史重取 API**。

严格限定在 \`CrazyA1ice/AStockDataTools\`，PR #297 仍 Open Draft；没有跨项目目录操作、没有 GitHub Actions、没有自动改写 Parquet/H5、没有启动下三只 QMT 缓存下载、没有本次所新增测试的实机通过声明。


## 2026-11-29：从 SHA-检查点实时重核绑定下一批 3 只股票的受控原生 241 重取

在用户实机 55/55 合成测试通过、12/12 恢复候选 DAT 验证、\`nov13-resume-32297cdfbf8e87474aa0ab45454240cde4087953d20b40fd85f374f1839e88d2.json\` 已独占保存并 SHA 验证的基础上，**仅行情工具**进一步实现受控下一批：

1. \`qmt_paid241_nov13_resume_audit_readonly.py\` 新增 \`--verify-checkpoint-fresh 原文件名\`，先读出原只读检查点的 SHA、验证原月 240 ledger SHA 未变，对全部 12 条 preimage/candidate/当前 QMT DAT 241 原始六字段重新逐只现场核验，并重采样当时下一批最多三只股票 DAT SHA 和 169 suffix。必须整个当前 JSON 报告和原检查点逐字段完全相同且无隔离异常、足额三只，才返回 \`PRIVATE_CHECKPOINT_MATCHES_FRESH_READONLY_AUDIT\`。该结果仅证明瞬时匹配，不是 QMT 下载授权。
2. 新增 \`qmt_paid241_nov13_checkpoint_batch_guarded.py\` 独立受控入口。默认无下载：调用上一条**实时**核对，且重新调用原 \`qmt_paid241_nov13_ledger_batch_guarded.plan\`，必须**顺序及 SHA 完全一致**。本次预期精确为 \`000008.SZ\`（\`3e7a9f2e9cb43a8bb516fce535310a83ed9e91f9f530dde234a084b815b568fb\`）、\`000009.SZ\`（\`e6a1ad2f84e453448e19eef91163ec96bd34d2492659d7f354c3503144c0576d\`）、\`000010.SZ\`（\`16e278c0592ec6a0847671acd9a63a3671cbd7bc8a8031b417d28c0ada3039f5\`），原 DAT 均严格 169 根 suffix、缺 09:30–10:41 的 72 根。
3. 仅在用户实际调用此新入口时显式给出**两个** \`--download\`、\`--allow-qmt-cache-mutation\` 开关，才会再交给原 \`B.run\`，随后原 \`F.run\` 会重新二次 SHA-pinned DAT 预检并独占备份三只原 DAT，调用 SDK 只更新真实 QMT cache 和项目内私有候选；不写旧 240 月账本、正式 Parquet/H5，不制造缺失的 09:30 盘前记录，不覆盖先前备份。受控 API 真实重取后再次使用 \`C.audit\` 验证之前恢复数 +3 且每只新候选真实 241 数据完整，同时确保零失败隔离，才报告 \`BOUND_THREE_PRIVATE_API_RECOVERY_VERIFIED\`。任何半途中断必须人工审阅原始私有 preimage，不会自动重试。
4. **新的项目内代码新增合成测试 11+18=29 项**，旧专项 13+20+22 项加新增 29 共计 **84 项**，截至提交时只知道上一轮 owner Windows **55/55 通过**，本次新增 29 项**尚未实机运行**；不能声称已补源到 15 只。保存的旧检查点在任何成功重取后必然过期，要重新只读审计并单独独占生成新检查点。用户可先只跑这 84 项测试以及两个入口默认只读的检查，之后再执行独立的双重授权最多三只试点。

只在 \`CrazyA1ice/AStockDataTools\`、\`D:\ChatGPT\AStockDataTools\` 原项目内操作；不创建根目录辅助工作树，不碰其他 Git 仓库，不触发 Actions、不自动合并 PR #297，未达到独立官方 DAY/购买版 241 认证前不允许生产 240→241 月库切换。


## 2026-11-29：用户 84 项实机回归中暴露 1 项真实 post-QMT 验收漏洞，已修复

用户本机在 \`26e42ba7402db9aefbb4c6b9dce0b2672efbee5d\` 的测试依次得到 \`13/13\`、\`20/20\`、\`33/33\` PASS，最后 18 项 \`qmt_paid241_nov13_checkpoint_batch_guarded\` 中的 \`test_13_post_cache_audit_fails_when_original_241_not_verifiable\` FAILED（共 17/18 PASS）。**测试阶段中止，未进入原预定 --download 命令**，本次实际新的 QMT 缓存下载 0、正式 Parquet/H5 写入 0。原私有恢复 12 / 5,215，剩 5,203；上轮已保存的原检查点依然可用但需重新现场核验 SHA 和所有候选。

根因：原下载后检查 \`len(set(post["verified_recovered"][].stock)) == pre_count+3\`，却没有同时核对 \`post["verified_recovered_count"]\` 是否等于真实详情行数和唯一股票数；模拟的“报告声明 14，详情中仍有 15 个唯一股票”竟会错误认定补源成功。**这是生产验收漏洞，不能删测试绕过。**

修复 \`qmt_paid241_nov13_checkpoint_batch_guarded.py\`：恢复后必须同时满足 \`type(post_count) is int\`、\`post_count == len(details)\`、\`len(set(stock_ids)) == len(details)\`、\`len(set(stock_ids)) == verified_before+3\`、无待审核异常、三只原计划股票各自出现。不一致立即 \`BOUND_BATCH_POST_RECOVERY_EVIDENCE_REVIEW_REQUIRED\`，不打印成功，不自动重试原 QMT DAT、原备份或任何来源。旧 \`test_13\` 保留，新增 **3 项**（报告高报总数、详情重复但唯一数正确、bool 伪整数报告），使整个专项从原 18 升至 **21**，总分组 **13+20+33+21=87** 项需重新在用户 Windows 实测。修改仅在 \`CrazyA1ice/AStockDataTools\` 现有 Draft PR #297 分支，**新的修复及新增测试尚未在用户机器验收**，不能声称恢复已达到 15 只。下一步先全部 87 项 PASS，重做原检查点 + 当前三只 DAT SHA 双重只读预检，再由用户执行原双重开关的一次三只补源，成功后生成新私有检查点。


## 2026-11-29：15/5,215 三只新 QMT 原生241实盘恢复，检出上传日志长行与回执数量不一致

用户 Windows 执行 SHA 固定版本 \`864a852be11e07ab788db2a44069cece76e12e87\`，得到 **13+20+33+21 = 87/87** 专项合成测试 PASS。随后原 \`nov13-resume-32297cdfbf8e87474aa0ab45454240cde4087953d20b40fd85f374f1839e88d2.json\` 检查点的 **12 只恢复证据和三只 SHA-pinned 169 根 suffix DAT** 双层只读预检通过。双重授权受控调用确实使用 SDK 只下载 \`000008.SZ\`、\`000009.SZ\`、\`000010.SZ\` 的 2026-11-13 一分钟历史，逐股 API 241 根、本地 DAT 241 根、两条 QMT API 路径六字段一致、原 DAT 的前镜像 SHA 备份及私有候选 SHA 均输出成功，\`BOUND_THREE_PRIVATE_API_RECOVERY_VERIFIED\` 报告 \`verified_recovered_after=15\`、\`market_files_written=false\`。基于这一下载及后续私有审核回执，**受控补源进度记录为 15/5,215**，按数量 5,200 尚未恢复。**没有独立官方 DAY 或购买版 241 语义认证，正式旧 Parquet/H5 未写。**

用户原 Windows 脚本还输出 \`QMT_15_RECOVERIES_NEW_CHECKPOINT_VERIFIED\`；新不可覆盖私有检查点磁盘路径为 \`D:\ChatGPT\AStockDataTools\ParquetLiveSync\work\qmt_paid241_nov13_api_refetch\batch-plans\nov13-resume-14d14ee467cee028881426997007a89b7f4138045a912c7b901278f96380521e.json\`，SHA \`14d14ee467cee028881426997007a89b7f4138045a912c7b901278f96380521e\`，保存后复核已显示 \`verified_recovered_count=15\`、待审核 0；下一批尚未下载的严格 169 suffix 候选 \`000011.SZ\` SHA \`1cb08ce978ee0d961d4d392b556069e89feb918dcbb268a2d29b481d73a17411\`，\`000012.SZ\` SHA \`e44a9a90ba23fec37fa6fa8e87c6e4cb766de8dc58e23013691ef6ef89d5387a\`，\`000014.SZ\` SHA \`51316ba5d5542c41a2df1f36f3408c67bbdf83561dbeef7984f9fad229b9fdfb\`。

**发现审计呈现不一致，需进一步核查磁盘原始 SHA 文件：** 用户上传的粘贴文本中，\`QMT_NOV13_RESUME_AUDIT\` 的 \`verified_recovered_count=15\`，但其中可见 \`verified_recovered\` 数组经 JSON 解析只有 **13 条**，遗漏 \`000010.SZ\`、\`000972.SZ\`；该行的约 8 KB 上传内容可能有复制/显示裁剪，但不能未经验证地判定是显示问题。此前本机执行命令检查了实际 \`@($audit.verified_recovered).Count -eq 15\` 并打印成功，但与当前粘贴的明细不一致。**在本机读取原始私有检查点验证条数、唯一股票身份以及现场复核之前，不自动执行下一批下载。**

安全硬化：在 \`qmt_paid241_nov13_resume_audit_readonly.py\` 中新增 \`validate_receipt_structure\`，既在私有回执独占创建之前，也在旧回执 SHA 验证并从磁盘重读后执行：要求 \`verified_recovered_count\` / \`isolated_for_manual_review_count\` / \`next_batch_count\` 均与实际明细列表长度一致，列表股票 ID 唯一且不与其他类型重复，恢复记录的 \`native_241_bars_verified=241\`，后续候选代码 SHA-256 完整且严格 169 后缀缺 72 根，原 5,215 账本 SHA、只读标记和不允许正式库写入的所有安全标记一致；哪怕某个修改者重算了伪造 JSON 的 SHA 和文件名，仍将硬拒绝 \`RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH\`。读盘验收回执中增加 \`verified_recovered_detail_rows\`、\`verified_unique_stock_count\`、\`next_batch_detail_rows\`，下一次用户粘贴时无需单行输出多千字才能比对。

新增 **8 项合成测试**，上轮已由用户 Windows 实测 **87/87 PASS**，新版专项总数 **13+20+41+21=95**；**新增 8 项尚未在用户 Windows 实测**。下一阶段建议只运行 **95 项合成测试 + 新检查点 \`--check-checkpoint\`（必须显示 15=15=15）+ \`--verify-checkpoint-fresh\`**，所有三项成功方可执行下一批受控 QMT API 三只补源。PR #297 保持 Draft，不启用 GitHub Actions、不合并、不改变正式数据语义。


## 2026-11-29：新 95 项测试的 41 项阶段性失败修复——合成账本数量为7而非5215

用户 Windows 在 \`003eb6ddf01f34539d33eefbb94ed6de0049c577\` 上，三重 SHA 专项 \`13/13 PASS\`、私有索引 \`20/20 PASS\`，但 \`test_qmt_paid241_nov13_resume_audit_readonly.py\` 41 项出现 **17 ERROR + 5 FAIL**，全部由新增 \`validate_receipt_structure\` 提前抛出 \`RESUME_CHECKPOINT_CONTENT_INVALID\` 而连带导致。原因已确定：该专项旧 \`setUp\` 只用 **7** 个股票代码伪造本地 \`B.legacy_allowlist\`，使 \`audit().old_240_ledger_stockdays=7\`，但新真实世界生产约束明确要求旧账本 **5,215** 个股票日。没有真实 DAT 损坏、没有在测试失败后的新 QMT 下载、本次实盘实际进度依旧 **15/5,215，剩余5,200**。

**本轮已修改 GitHub 代码（还需 Windows 跑）：**
- 仅在专项合成 \`setUp\` 中保留前 7 个原股票的全部既有测试语义和下批选股顺序，追加不重复的 **5,208** 个六位字符串股票代码，令本地合成 \`B.legacy_allowlist\` 精确等于 **5,215**，恰好模仿生产旧账本数量，同时仍完全模拟、不会访问 QMT SDK 或生产数据；原 41 项测试及新增 8 项**均原样保留**，不删除、跳过或减弱任何错误断言。
- **生产 5,215 条旧月账本 SHA/日键约束不放宽**，\`RESUME_CHECKPOINT_CONTENT_INVALID\` 硬校验保留。\`audit()\` 额外在输出只读结果前主动调用 \`validate_receipt_structure(report)\`，确保不仅是写私有检查点时，直接输出的只读 JSON 也已经自洽；\`save_checkpoint\`、\`check_checkpoint\` 继续强制同一结构检查。
- 当前四专项总计 **13+20+41+21 = 95 项**；只有前一轮 **87/87** 已在用户 Windows 通过，最新 95 项仍需完整重跑确认。下一步先用固定 SHA 更新项目内工作树并执行全部 95 项测试，再只读校验已存在的新检查点 \`nov13-resume-14d14ee467cee028881426997007a89b7f4138045a912c7b901278f96380521e.json\` 实际内容是不是 **15 条 241 证据、15 个唯一股票、0 个隔离、3 个 next batch**；还要用实时 DAT SHA 和旧月 SHA 做二次只读重核，必要时停下，不可直接假定粘贴记录缺行只是显示裁剪。

本次不启动 \`000011.SZ\`/\`000012.SZ\`/\`000014.SZ\` 的下一轮下载，不触碰正式 Parquet/H5、历史备份或其他 Git 项目，保留 PR #297 Draft，不使用 GitHub Actions。
