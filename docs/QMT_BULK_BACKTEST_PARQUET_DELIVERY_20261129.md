# 2026-12-01 CRITICAL CORRECTION — purchased 1m baseline is NOT proven 240
Owner required ONE minute format matching purchased Parquet. Recovered pre-QMT TDX-vs-purchased-Parquet audits for 2026-09-28, 09-29, 09-30 (SH600000, SZ000001, SH600519) explicitly report 241 PURCHASED 1m bars per stockday, versus 240 TDX/lc1 bars. Purchased 09:30 is an independent record. A separate prior audit of SZ000001 and SH600000 reports folding purchased 09:30+09:31 to match TDX 09:31, and labels the 240 candidate `eligible_for_automatic_production_union=false`. This disproves the assistant's false claim that the paid September original is 240. Those 2026-09 audit manifests were stat-only (not SHA-authenticated original source bytes): they establish sampled 241 original days, not an all-years all-stockdays certification.

Old installed 20:05 task runs `run-market-catchup.ps1` -> `update-market.ps1` -> `update_market.py` -> `market_month_storage.py`. The old `normal_qmt_day` calls `adapt_241_private` to produce 240 (09:30 folded/discarded) and `install_month` writes monthly 240 into `D:/stock/AllCycleAStockData/1min`. That differs from sampled purchased original 241, regardless of OHLCVA sum conservation, and must NOT be described as purchased format compatible without full original content audit. This is an ACTIVE production semantic mismatch to investigate BEFORE another 20:05 physical 1m append. Existing downstream 5/15/30/60m and day/week/month require provenance and affected-month impact audit. No auto-promotion from QMT private overlay to canonical paid layout is authorized.

New QMT bulk work preserves verified native 241 and volume factor 100, amount factor 1 from 2026-09-30 category anchors in private stage; its 241 extraction is potentially useful as restoration source, but is NOT a second permanent production database. Owner wants exactly ONE canonical Parquet aligned to original purchased source. Next safe steps: (1) READ ONLY establish original 2026-09 exact grid, 09:30 values and schema via original SHA-pinned file, plus representative earlier-year originals; (2) READ ONLY inventory 2026-10/11 affected monthly physical files, source records and transaction ledger, distinguish original 241 from converted 240 stockdays and investigate duplicate/partial days; (3) fix existing one 20:05 updater and ledger to 241 policy, use existing accepted QMT private batches to avoid re-download, test with dry-run and fail-closed, repair affected dates only after proof/backup; (4) then retire parallel persistent 241 private data after canonical ingest is verified, keeping only minimal provenance. Do not deploy a new 17:30 task. This current GitHub documentation change does not change or disable the user's already-installed Windows 20:05 task.


---

# QMT 批量补缺与回测优先交付主线（2026-11-29）

> **决策：停止将 2026-11-13 每次三只股票的原生 241 补源作为回测前置条件。** 保留原有 21/5,215 条原始恢复证据及不可变回执，不删除/重写；把主线变为从付费 Parquet 最新可用日期之后，用 QMT 批量回补到最近一个**已收盘的真实交易日**，先提供可用于回测的只读联合数据，再做旧 240 月数据库迁移与长期精修。此方案不改变已购买 Parquet 字节，不自动迁移 2026-10/11 旧 240 数据，不自动启动正式任务计划。此文档不是“已完成全市场回补”的声明。

## 1. 目标与边界

- **P0 可回测**：原始购买 Parquet、已有合法只读历史视图原地复用；QMT 新增数据只写本项目 Git 忽略的私有差量。联合查询对同一 (period, symbol, ts) 永远优先已证购买键，增量只补缺。产生准确的日/证券/周期覆盖与缺口账本；不将没有证据的交易日说成休市、已覆盖或完整。
- **P0 交付时间窗**：以真实源中每个周期的最后有效交易时刻为下界；首轮需要重点覆盖 **2026-10-14～2026-11-27**。本设计写于周日 2026-11-29，**11-28/29 不生成股票行情**。以后终点使用 QMT 官方交易日历、已收盘并且本地 QMT 有完整来源的日期；交易日历查询失败时不“靠周一至周五”自动续写。
- **P0 最小类型**：按实际需求先完成 `1min` + `day`（QMT 原生 `1m`、`1d`）。原购买版 1min 在已核验的 2026-09-30 为 5,650/5,650 个股票日、**09:30 独立 + 常规 240 = 241 根**。不可用 240 根补造 09:30，也不可从 1m “推断”日线的完整有效市场覆盖。日线直接读取独立 QMT 1d，并明确除权口径。
- **P1 八周期**：从通过独立真实时标、价量额守恒的 241 根，派生 5/15/30/60 分钟（48/16/8/4 根）；由有效 day 派生周/月。旧日线与新分钟的报价/复权/成交量单位差异可列为非阻断研究项；关键 OHLC 几何、漏时刻、单位未证实、重复键、字段非有限必须隔离，禁止把未校准数据偷偷混进标准八字段。
- **来源身份**：区分“QMT 两读路径一致”“与原购买重叠样本对齐”“与独立官方 DAY 一致”“可用回测层”“购买语义认证”“准许生产归档”六个标记，**不得互相替代**。QMT 的缓存可被终端其他行为更新；原文件完整 SHA 漂移而目标股票日 241 六字段不变，仍要记录指纹变化，但不必把整个回测项目停下。

## 2. 数据布局和唯一入口

原购买 `D:/stock/AllCycleAStockData/{1min,5min,15min,30min,60min,day,week,month}` 永不由新补丁入口写入。已有 Hikyuu 原始 H5 不动。既有旧 `market_update` 和旧 240 SHA 账本保留；新版开发不得默默调用 `market_month_storage.install_month`、`local_layout.write_month` 或旧八周期生产 `-Apply`。

新目录（项目内、Git 忽略）：
```text
ParquetLiveSync/work/qmt_backtest_bulk/
  calibration/            # 与 2026-09-30 购买原件 SHA 绑定的 1m 时间/量额重叠验证
  shards/1min/...         # 仅合格的 241 原生分钟股票日/有界证券批次
  shards/day/...          # 直接从 QMT 1d 取得的独立日线，不伪造源
  receipts/...            # 每一批 SHA、原来源、区间、股票列表与错误统计
  coverage/...            # 准入/隔离/待补/无目标证据独立记录
```

- 分批采用 10～20 个证券（先 3 个离线/真机冒烟，再 10、20），每个运行窗口控制在一个交易周到一月。QMT `xtdata.download_history_data2(stock_list, '1m' / '1d', ...)` 为**缓存可变操作**，须同时显式 `--download --allow-qmt-cache-mutation`；本地读取 `get_market_data_ex(..., fill_data=False, dividend_type='none')` 防止“自动填缺”；按股票分组再按日期验收，不能将整批一个错误扩大成全市场失败。该 API 的回调进度**不代表每只股票均已下载完整**，必须进行实际 K 线校验。
- 按证券、日期独占创建的 stage 和回执，重跑时只复用 SHA 完整且原来源/规则/覆盖计划一致的已合格文件。收到中断/残留临时文件或同一日期不同版本回执时标记人工复核，**不自动删除或覆盖**。单个失败股票日必须留缺口而非生成插值 K 线。
- 可读取购买原始数据+私有差量的联合视图**按键去重并明确优先级**，不使用物理文件简单 glob 导致旧 240 月的同键重复。旧 240 的 2026-10/11 物理文件是历史事实/对比参考，不能当作合格 241 原生 source；上线回测查询前须明确所选择基线/排除月份。

## 3. 必须做、但只做一次的格式校准

| 维度 | 购买 Parquet | QMT | 准入 |
|---|---|---|---|
| 字段 | `ts:int64, symbol:string, OHLCVA:float64` | `time,open,high,low,close,volume,amount` | 只变更列名/类型/证券前后缀，拒绝空或不支持的字段 |
| 时区 | 项目既有北京时间毫秒键 | QMT 毫秒/时间标签 | 真实 2026-09-30 重叠样本定位，固定 +08:00，拒绝混乱时标 |
| 证券 | `SH600000` / `000001.SZ` 等 | `600000.SH` 等 | 标准 `SH/SZ/BJ` 前缀，保留原证券和来源 |
| 1min | 09:30 独立，09:31..15:00；241 | 原生可能 241/240/169 | 仅完整 241 进入 241 回测视图；不填 09:30 |
| day | 实际供应商交易日/时标 | 1d | 先按日独立入源；交易日历/停牌/未上市分清楚 |
| 单位/复权 | 原购买单位与调整方式 | QMT `dividend_type='none'` | 使用重叠期实证 OHLC/volume/amount 倍率；任何不确定项单独列账而非声称“完全对齐” |

建议复用 `qmt_1m_pipeline.overlap_calibrate`、`qmt_1m_probe.normalize_frame`、`local_layout.validate_schema`、`market_month_storage.adapt_native_241_private` 的成熟约束。旧 `offset_ms!=0` 的 240 END 口径标定**不得自动应用到 241 源**。当 241 口径时间/量额尚未统一时允许形成有来源标记的**隔离原生档**，但不能伪装为购买 Parquet 的合格标准层。

## 4. 推进与验收：按结果交付而非无限门禁

1. **D0 文档与只读端到端预检**：验证已购 2026-09-30 schema/样本、QMT API 可用性、股票范围及 2026-10-14～11-27 交易日列表、输出受控小批计划；默认零 QMT 历史下载、零市场写入。
2. **D1 真实三股票试点**：批量历史 1m+1d，和 2026-09-30 原购买重叠核对量额倍率、241 09:30 时间标签；对目标窗逐交易日独立统计 `complete_241` / `incomplete` / `no_data` / `source_mismatch`，新建带 SHA 私有 shard 与回执，合格部分保留。无下载授权默认仅审查已有本地缓存。
3. **D2 全市场小批回填**：先 10 后 20 证券每批，限制回调/缓存/网络压力，控制频率和每批最大日期范围。使用断点续跑、源记录 SHA、每批覆盖清单和失败单独重试授权。完整样本可直接加入回测视图，不需要等 11/13 的 5,215 全部重取。
4. **D3 回测读取入口**：证券/起止日期/周期的完整只读拼接；按键购买优先，逻辑 overlay 版本 SHA，提供 `coverage_status` 与来源/质量元数据；可通过固定真实日期样本回归验证输出，而不是依赖整库迁移。用户可立刻恢复回测工作。
5. **D4 每日增量**：仅已收盘且交易日历认可的新日，单次只读取未覆盖股日；同一原样源 SHA 复用；每天更新 day+1min，再派生其余周期。任务计划必须在手动验收后独立启用。

**P0 完成定义**：至少可在回测读取入口连续按日期检索既有购买历史与已经准入的 QMT 新股日，输出准确覆盖/隔离统计及样例 OHLCVA；可以声明“回测可用的覆盖范围”，**不允许**声称 100% 全股日无缺、官方 DAY 认证或购买商无差异。对价量单位不明的字段必须显式隔离或禁止用于策略交易额指标。

**不再作为 P0 门槛**：每三只的 11/13 原始 DAT 完全重取、2011～2026 所有历史 H5 一致性证明、各供应商个别报价细微差异的长期研究、完成旧 240 月库物理迁移、八周期所有历史精度零差。旧 PR #297 继续 Draft，不修改/合并；质量治理 PR #263 保留独立推进。

## 2026-11-29 Windows 检查补充：QMT 重叠样本根数门禁分离

第一轮本机结果：固定源码 `f79f95a` 的 36/36 离线测试通过，原购买 2026-09 1min 文件 28,547,414 行、原始 SHA256 `f2ce503fa3b779f8f1364551b675f56c85c7693818258fb8262a6a5f164b6a53`、八字段兼容。缓存只读读取 2026-09-30 的 `600000.SH`、`000001.SZ`、`688001.SH` 均未过“严格完整 241”门禁；**当时诊断未输出真实缓存根数，不能据此判断这三只一定是 240、169 或空缓存**，更不能由此否定其时间与量额尺度可能可比较。

从该结果起，先执行 **真实缓存格点诊断**：`EXACT_NATIVE_241`、`REAL_240_MISSING_0930`、`PARTIAL_OR_OFFGRID_NOT_241`、`NO_CACHED_MINUTES`，输出首尾时刻、缺失格点数量与前 8 个格点。只有缓存至少 200 个真实、非 offgrid 的分钟记录才进行价格/量额重叠校准。**240 条完整真实连续分钟可用于真实 OHLCVA 重叠尺度校准，但不等于提供 241 根物理日，也不授权自动升级旧月文件。** 严禁制造 09:30、零成交假 bar 或虚构 240->241 对齐键。校准结果仍明确标记 `purchased_241_append_authorized=false`；原始 Parquet 只读，QMT 历史下载零调用。

**下一阶段取舍**：若 240 根能校准通过，应增加有明确 `native_240_no_auction` 来源元数据的可选回测数据层，而不是让强制 241 门槛挡住全市场研究；但该可选 240 层不等同于 241 标准月库，策略读取必须显式选择并知道 09:30 缺失。优先开发可用的购买优先联合读取入口与覆盖告警，不再把正式月迁移绑定在回测 P0 上。真实库存只以用户本机回执为准。

## 2026-11-29 本机最新核验：校准锚点不在 QMT 缓存，允许一次性受控补源

固定 `f1d714ecf28c153edabefdd53d3f4285a544cca5` Windows 结果：**44/44 项离线测试 PASS**；`2026-09-30` 的三只重叠锚点 `600000.SH`、`000001.SZ`、`688001.SH` 都是 `NO_CACHED_MINUTES`、`BARS=0`。这只说明 **本地 QMT 1m 缓存里没有该锚点日**，不能说 240/241 格点或价量额单位不兼容。

新命令将 `--action overlap` **默认只读**保持不变；仅当同时出现 `--download --allow-qmt-cache-mutation`、股票列表恰好为上述三个固定锚点、真实付费 2026-09 文件 SHA256 仍为 `f2ce503fa3b779f8f1364551b675f56c85c7693818258fb8262a6a5f164b6a53`，才允许一次调用 `xtdata.download_history_data2` 获取 **20260930 当天、1m 周期**。提前独占创建只含元数据的下载意图 JSON，失败后严禁自动再调用下载；重复相同命令也被意图文件阻断。然后自动运行现有 241/240/169 格点诊断与真实重叠 OHLC/量额倍率核对；无原生 241 时不虚构 09:30、无校准结果时不发布回测标准视图。**下载仅修改 QMT 客户端自己缓存和本项目私有意图元数据，原始付费 Parquet/H5 不变。**

新增 7 项独立离线用例，代码合计 **51 项用例（只有前 44 项已经在用户 Windows 验证）**。实机三锚点下载/校准与后续全市场增量补源尚未执行；回测读取入口仍在 P0 待办。用户须先验证 51 项后再调用一次下载，无论成功或中断都应提交真实输出进行下一阶段判断，禁止自动重试。

## 2026-11-29 本机真实校准 PASS，开发进入回测联合视图

本机固定提交 `daf5f549cf500e016fcac37bf3d0efbd7350c613` 验收：**51/51 Python 离线测试 PASS**，一次性 2026-09-30 QMT `1m` 真实下载及比较：`000001.SZ`（SZ）、`600000.SH`（SH_OTHER）、`688001.SH`（STAR）均 **241/241 原生完整**，`OFFSET_MS=0`，`VOLUME_FACTOR=100`，`AMOUNT_FACTOR=1`，`OVERLAP_MEASURED_NATIVE_241`。这一结果是已知三类别锚点重叠通过，**不构成所有个股/BJ/其他周期普遍认证**，更不等于 2026-10～11 全市场已经下载。

本阶段新增 `qmt_backtest_calibrated_overlay.py`：

1. `--action seal`：只读 QMT **现有** 2026-09-30 缓存，重新与真实付费 1min 重叠证明，然后仅创建 SHA 绑定的私有 `calibration/paid-20260930-three-anchors-241.json`。不重复历史下载、不改源 Parquet；全部三个锚点 241、真实价格拟合 >=0.91、匹配 >=200、volume 100、amount 1、offset 0 后才封存。BJ 未覆盖，单独隔离。
2. `qmt_backtest_bulk_private.py --action stage --download --allow-qmt-cache-mutation`：允许每批 1～20 股票 + 1m/1d、窗口 <=63 天的 QMT 缓存下载，**写入一次性私有下载意图；失败后不自动重试**。不能伪造缺失 09:30。若某次中断，改用 `--action stage-cache` 读取 QMT 已有缓存尝试私有分区暂存，不重复下载。
3. `--action build`：只从 SHA 验证通过、每个股票日原生 241、时钟严格匹配的 `shards/1min` 私有数据中产生 `overlay/1min` 私有已校准 Parquet。按照来源类别锚点倍率转换量额，不改 OHLC 和毫秒时间戳；保留实际 09:30，缺失日单独计数，异常股票隔离。原始购买 Parquet、旧 240、H5 都不写。
4. `--action query` / Python `query(root,work,stock,start,end)`：提供首版 **单证券、最多 63 自然日的只读回测接口**。自 2011 起的原付费历史只读取 2026-10-13（含）之前原件；2026-10-14 起只从上述已校准私有补丁读取，不把旧 10/11 月 240 混进 241 视图；严格拒绝重复 (ts,symbol)，返回 `purchased_rows`、`calibrated_qmt_rows` 及真实行情行。此为第一版回测入口，尚非全市场终态，不能宣称所有股票日均有数据。

批次流程先做固定 3 锚点 **2026-10-14～2026-11-27** 实机冒烟，验证 cache download → 私有 raw → 转换后的私有 241 → 只读 query。新 55 项 bulk 测试 + 17 项 overlay 测试只是提交的合成用例，**尚未在 Windows 实机运行，不能写 PASS**。一旦冒烟通过，批次扩至 10～20 股票，补充按 QMT 证券列表自动分批及每日增量、day 的独立单位校准/读取，逐步连接 BackTestPlatForm。正式购买数据 physical 迁移不是 P0 门槛。

## 全市场当前沪深A股批次调度器（已提交，尚未实机验收）

`ParquetLiveSync/qmt_backtest_catchup.py` 提供：
- `--action plan`：**只读**调用 QMT `get_stock_list_in_sector("沪深A股")`，生成排序稳定的 SHA 计划，20 只/组；QMT 板块如未缓存或返回数量异常，阻断而不是声称全市场无数据。当前板块成分不是可证明的历史退市股票全集，BJ 暂不纳入本三锚点尺度校准。
- `--action run --download --allow-qmt-cache-mutation --start-batch 0 --max-batches 1`：显式授权后执行有限数量的批次，调用受控 `1m/1d` 源采集、私有 241 对齐与已经校准的 1min overlay 构建；每组拥有不可覆盖的 manifest/回执，覆盖零合格 1min 时立即停止，不能把全市场空数据误报为完成。仅 QMT 客户端缓存和项目私有 work 写入，不修改购买原件。
- `--action recover`：对当次已尝试但中断的批次仅重新读取缓存并重建私有收据，**禁止自动重新下载**。
- `run-qmt-backtest-first.ps1`：默认 `inspect` 仅运行 85 项合成测试并通过只读缓存重新封存校准；显式 `-Mode download` 才对固定三只锚点运行 2026-10-14～11-27 的首批 QMT 缓存下载、私有暂存/校准与只读回测查询；`-Mode recover` 只读恢复本地 QMT 缓存。

性能保护：正式 catch-up 单次先验证全局购买源 SHA 与校准回执，并将它在进程内复用，避免对 2026-09 约 2855 万行原文件为每组 20 股票重新做全文件哈希。

**当前准确状态**：51 项此前 Windows PASS、三锚点 241/0ms/100/1 已真实验证；后续提交的 55 项 bulk + 17 项 overlay + 13 项 catchup = **85 项测试仅已编写，用户尚未回传本机结果**。脚本及 full-market 调度器未在 QMT 用户机器上真实执行；不能称“补齐到 11/27 已完成”。P0 完成仍以真实回测查询取得新股日和覆盖缺口账本为准。

## 2026-11-29 本机首轮端到端成功：已可查询 33 个交易日的 1min 回测数据

用户 Windows 固定提交 `e01adc746802f17e8f8b67d2b15189cebf2958d3` 实际验收：

- 55 项 bulk、17 项校准 overlay、13 项当前市场调度器：**85/85 合成回归 PASS**。
- QMT 既有的三类锚点 2026-09-30 校准成功封存，回执 SHA256：`a55b032066f0a87168c19db34576354d50a8fb762e1038dd1cb29d78cb71bb5e`。
- 2026-10-14～2026-11-27 QMT 批量 `1m/1d` 私有采集三股成功，`1m` 三股各 **33 个真实交易日 × 241 = 7,953 条**，共 **99 完整股票日、23,859 根真实分钟**，三股 `overlay/1min` 的已校准 SHA 回执均成功，`600000.SH` 端到端只读 query `calibrated_qmt_rows=7,953`、原购买库未改变。
- 注意：`1d` 三股票日覆盖分别 **33、27、33**，`000001.SZ` 的 2026-11-20、23、24、25、26、27 六个交易日 QMT 日线没有记录。**不能因为 `accepted_shards=6` 就误称六个完整来源分片无缺口**。这六天的分钟线虽有完整 241 根，仍不构成独立的官方日线认证；允许后续为回测建立来源明确的“分钟推导临时日线”，但须与独立真实 QMT 日线分层并列、不可伪称 1d 官方源。
- 旧“11/13 每次三只”恢复策略不再阻塞回测。原购买 Parquet/H5/240 月库仍未改写。回测联合查询首个功能切片现已在本机运行，**全市场覆盖、日线直接查询、八周期及日增量仍待完成**。

下一阶段应以单独的 **stock-days 覆盖报告**为标准，把 `1m/1d/overlay-1min` 各自的分片 SHA 和真实 `accepted_days` 与 `rejected` 统计，而不是仅报告文件分片数；然后逐次跑 QMT 当前沪深 A 股 20 股票/批次，先检查首批返回与覆盖，再扩充批次。日线丢失不能使已完整校准的分钟线回测查询失效。

## 首次真实批量成功后：按股票日覆盖审计与首组 20 只市场回填（待本机验收）

增加 `qmt_backtest_stockday_coverage.py`：不连接 QMT，不修改任何市场或私有数据，只用既有来源/校准回执、SHA 和 Parquet footer 实际统计 `1m` 原生完整股票日、QMT 独立 `1d` 股票日、`overlay/1min` 已校准股票日，分别列出缺失股票日与来源原因；不从 1 分钟推断为官方日线。它能够直接捕捉本轮 `000001.SZ` 的真实日线六日缺失，而非仅输出 `accepted_shards=6`。新 `qmt_backtest_catchup.py` 每一批的不可变私有回执也纳入同样的股票日覆盖统计与日线缺口数。

增加 `run-qmt-backtest-market-batch.ps1` 单行入口：默认 `-Mode plan` 先执行所有 **94 项已编写但新版本尚未在 Windows 验收**的 Python 合成测试、读取已存在的 3 股真实分片及其 SHA、QMT 当前沪深 A 股板块快照；本动作**不下载**、不写正式数据，也不保存全市场计划。显式 `-Mode run -StartBatch 0 -MaxBatches 1` 则根据刚才预览的 `plan_sha256` 约束最多一个 20 只股票的批次：如板块名单变化则阻断下载，完成后写 QMT 1m/1d 原生私有分片、已校准 1min 私有 overlay、stockday 缺口报告。失败后绝不重复执行下载命令；用 `-Mode recover` 对相同计划的已存在 QMT 缓存只读回采。

当前受控回测层并非官方 DAY 认证；原购买 Parquet/H5 不写，未执行的 20 只批次不报完成。**应先让真实第一批通过后再增加最大批次**，避免重演逐 3 只旧路径，也避免没确认数据时一口气发起全市场无效流量。

## 2026-11-29 下一阶段：固定原始 262 批计划自主连续回填（代码待实机验收）

用户 Windows **上一固定版本**真实运行：**94/94** 合成测试 PASS，`沪深A股` 当前快照 **5,225 只/262 批**，固定计划 SHA256=`5046ad9c3a5b9025dc2496f9a2a4475c3cc768d3668258f77e79840308817b59`；**第 0 批 20/20 只全部校准**，**660/660 完整原生 1m 股票日（159,060 分钟记录）**，独立 QMT `1d` **654/660**，六个缺口已记录。**未完成的 261 批不能预先报告为下载成功。**

本阶段针对连续下载新增以下实际代码：

- `qmt_backtest_catchup.py --use-pinned-plan --expected-plan-sha256 ...`：从本地原始不可变 `coverage/catchup-20261014-20261127.json` 读取完整历史批次分组，校验原文件内容 SHA、固定顺序、每组 20 只、全部证券、市场窗口；**不再重新读取 QMT 会随时间变化的板块列表**。任何计划缺失、被改动、日期/股票分组不符都在调用历史下载前阻断。原计划只支持当前沪深 A 股快照，不包含可证明完整的历史退市或北交所全集。
- **已完成批次必须先二次核验再跳过**：验证批次回执的 plan SHA、计划文件 SHA、股票与窗口、全部私有 `1m/1d/overlay` 分片内容 SHA/Parquet footer、真实股票日覆盖计数与缺口原因、校准证据来源。任一漂移时停止，不直接重新下载或覆写。破损/悬空软链接回执严格拒绝。
- `--action status --use-pinned-plan`：**只读**遍历并验证当前所有已完成批次；输出已验批次数、下一个未完成索引、完整原生 1min 股票日、独立 QMT 1d 股日、回测校准 1min 股日以及 QMT 1d 真实缺口，不连接 QMT 也不触发历史下载。
- `--action recover`：仅当对应批次确实存在同一窗口/股票/周期的不可变 **QMT 缓存下载意图**时才允许从缓存重读。不能对从未下载的下一批调用 `recover`，避免写入永久空数据回执；发生历史下载中断后不能无脑再次 `--action run`。
- `run-qmt-backtest-continuous.ps1`：默认 `-Mode plan` 是完整 **108 项已编写离线回归** + 固定计划与已有批次 SHA 覆盖只读检查；显式 `-Mode run -MaxBatches 25` 会自动从第一个未完成批次继续，依序每批最多 20 只、同时下载 QMT 1m/1d、生成独立私有 calibrated 1min 回测候选并输出即时进度。**任何批次出现错误就停止，不重试同一批 QMT 缓存写入**，可在证据核实后针对之前尝试的批次使用 `-Mode recover`。
- 新增后的合成测试共 **55 bulk + 17 overlay + 28 catchup + 8 stockday = 108 项**。**这 108 项尚未在用户 Windows 执行；此前的 94/94 是独立已验证事实**。连续回填运行结果以用户 Windows 回执为准，不能凭提交记录宣称完成更多股票。

下一工作仍是根据真实连续批次缺口/执行效率优化批次吞吐，并实现 QMT 1d 独立校准与日增量自动更新。原购买市场 Parquet/H5、旧 240 物理月和已存私有档均不删除、不迁移、不覆盖；不使用 GitHub Actions。

## 2026-11-29 23:08 用户本机进展：全市场已完成 76/262 批

用户 Windows 固定上一提交 `fc98b9f0802b5a238c0b27721dc2e9bcb38741f2` 第二次连续执行结果：

- **108/108 项当时的离线合成测试 PASS**。启动前回执已核验 26/262 批，完成 520 只股票，原生 1m 完整股日 **16,907**、独立 QMT 1d **17,072**、QMT 1d 缺口 **88**。之后连续执行第 26～75 批共 **50 批**、1000 个股票账户，`QMT_PINNED_CONTINUOUS_BATCH_PASS` 输出确认 **50/50 批实际完工**，没有自动重做旧批次。
- 本阶段累计 **76/262 批、1520/5225 只股票已尝试**，覆盖当前静态沪深 A 股板块计划约 29%。隔离情况：此前 4 只 + 本轮新增 8 只 = **12 只隔离**，故 **1508 只股票拥有至少一个已校准 1min 私有股日分片**；此计数不是“1508 只每个交易日皆有数据”。源 H5/购买 Parquet/旧240库仍无正式写操作。
- 上传的控制台长日志有第 65–67 批输出折叠，尽管最终确认 `completed_batch_indices=[26..75]`，**不能用日志可见部分推断精确全量分钟/日线股日覆盖率与全部隔离证券代码**。应使用固定计划 + 76 份 SHA 校验回执重新统计。
- 剩余 **186 批、3705 只当前板块快照股票**，继续使用原始计划 SHA256 `5046ad9c3a5b9025dc2496f9a2a4475c3cc768d3668258f77e79840308817b59`，不变动任何已完成数据。

据此新版本把 `qmt_backtest_catchup.py --action status --use-pinned-plan` 扩展为一次只读严格校验并汇总全部 completed receipt，准确列出 **verified_stock_shards、calibrated_stock_shards、isolated_stock_shards、isolated_stocks（含 batch_index、code、reason）**，同时汇总 **expected_stockdays_if_continuously_listed、calibrated_1min_gap_stockdays_in_completed_batches、QMT 1d 真实缺口**。隔离股票日不自动伪造或覆写。对应 PowerShell 连续入口 `run-qmt-backtest-continuous.ps1` 将打印详细隔离信息，进入下一轮前复核 SHA 后按原有不可变计划安全继续。

新代码源测试 **55 bulk + 17 overlay + 30 catchup + 8 stockday = 110 项（仅编写，还没有本机回传110/110 PASS）**。此前 108/108 PASS 仅适用于上一版本。继续执行时应先实机验证新 110 项，再根据实际情况从第 76 批开始；失败不重下，用原始尝试凭据只读恢复；最大批次由用户 Windows 前台任务显式参数控制。

## 2026-11-30 首次全市场任务完成：262/262 批，正式转入缺口审计与日增量

用户 Windows 日志 `粘贴的文本 (1)(20261130-110653).txt` 对固定提交 `627800375a16e902a2ec3c8879a5530ec7b96fe4` 的实测表明：

- **110/110** 当时合成测试全部 PASS；再次 SHA 复核第 0～75 批已完成 **76/262**，**1,520 只尝试、1,508 只有校准私有分钟分片、12 只隔离**；当时已完整原生/已校准 1min 股日 **49,423**，QMT 独立 1d **49,876**，已完成子集的 1d 缺口 **284**，条件连续上市的 1min 股日缺口 **737**。
- 本次随后一次完成 **第 76～261 共 186 批**，`completed_batch_indices` 包括全部 186 个连续批次，`QMT_PINNED_CONTINUOUS_BATCH_PASS`。本次新隔离 **22** 只，累计 **34** 只。**总 262/262 批、固定首次市场快照中的 5,225/5,225 股票已经尝试处理**；按历史批次被接受的单股校准分片计 **5,191 只**。这是 **first-pass processing complete**，不是每股每个交易日都完整。
- 上传的 408 行大日志中某个批次（如 253）缺失独立可解析的 `BATCH_COMPLETE` 行，但最终批次列表已确认包含它；所以总分钟股日数/日线股日数**不得从被截断的日志求和**。须使用用户本机 `--action status --use-pinned-plan` 从 **262 个原始 SHA 分片回执、Parquet footer 和每股各周期 accepted_days**读取精确覆盖及隔离列表。不重做下载。
- 所有批次的 `market_files_written=false`；原购买 Parquet、H5、旧 240 物理月库未授权更改；QMT 原生源和已量纲校准的回测 1min 仍位于项目私有候选层。
- 第一轮原始 `沪深A股` 市场快照并非历史上市/退市全集，也不包括 BJ。隔离股票可能对应某日无 QMT 原生分钟，不等于源文件损坏；原来的 `OVERLAY_RAW_SHA_INVALID` 一词包含了 **没有生成 Parquet、source receipt 的 accepted_days=0** 的情形。新 `explain_isolation` 将查看真正来源回执，区分 `NO_QUALIFIED_NATIVE_1MIN_STOCKDAYS`、`MISSING_NATIVE_1MIN_RECEIPT_REVIEW_REQUIRED` 与 `RAW_REFERENCE_MISMATCH_REVIEW_REQUIRED`，不补造数据也不擅自重新下载。

### 新增下一交易日增量路径

新 `ParquetLiveSync/qmt_backtest_incremental.py` 以**此前已 SHA 固化的原始 5,225 股票计划**派生新日期窗口（默认演示 **2026-11-28～2026-11-30**，其中 11/28–29 周末不产生交易日），冻结新计划到独立的 `coverage/catchup-YYYYMMDD-YYYYMMDD.json`，不得覆盖先前 2026-10-14～11-27 的物理源或私有回执。限制 **最后已收盘日、最长 63 自然日、禁止与任何现存私有日期窗口重叠**。默认 `plan` 完全只读；`prepare` 只写不可变私有计划；只有明确选择 `run --download --allow-qmt-cache-mutation` 才允许批量读取/下载 QMT `1m+1d` 并生成按 volume×100、amount×1 校准的新窗口私有 1min。缺交易日、源未授权/源 SHA 变化、任何下载中断均停止；`recover` 仅已尝试下载的批次允许 cache-only 恢复。

`ParquetLiveSync/run-qmt-backtest-incremental.ps1` 一条 Windows PowerShell 命令：首先在用户机器执行五套 **127 项新版本合成离线测试（此前实机只验证旧 110 项，新代码尚待验证）**，再只读二次 SHA 核验全部 262 批、输出精确隔离分类与 1m/1d 股日；之后根据显式 `-Mode plan|prepare|status|run|recover` 检查或受控执行新日期窗口。后续新增 IPO/退市或北交所股票应建立另一条受控 universe refresh 管线；不能声称固定 5,225 股票增量覆盖新上市股票。

首次回填已经完成，本阶段应优先**核实真实审计缺口 → 完成首次增量的 11/30 股票日 → 搭建连续日增量方案 → 回测平台真实查询对接**。不重跑历史所有 262 批。

## 2026-11-30 首次全市场 11/30 日增量：第 128 批前的交易日历网络中断

用户 Windows 本次 **2026-11-28～2026-11-30** 日增量运行展示：
- 独立派生增量计划的批次回执前缀 `batch-e32173a6460abd21-...`，从用户截取的 `119～127` 批均显示 `BATCH_COMPLETE`；按脚本顺序，当前原始窗口 **第 0～127 批已处理（2,560 股票请求）**，第 127 批 `calibrated_1m_stocks=19, isolated=1`。一次增量每个实际完整股日=241分钟，与此前历史窗口每股33股日的计数不可直接等量比较。
- 第 128 批 **已打印 BATCH_START**，随后 `func:getTradingDatesByMarket` 抛出 **error id 10054, isNetError=true, 远程主机强迫关闭现有连接**。这是 QMT SDK 的 **读取交易日历网络调用**，而非 OHLC/量额校准失败。旧 `B.run(stage)` 的调用次序严格是 `get_trading_dates → parse_calendar → 记录排他下载意图 → download_history_data2(1m/1d)`，因此这条异常按源码发生于**下载意图写入之前**；不过任何重启仍必须验证是否存在此前的同批下载意图，不能只凭日志断言本机回执不存在。
- 此错误在旧版本统一输出 `qmt_cache_may_have_been_modified=true`，属于对任何 `run` 失败的一般保守标志；具体到 **10054 出现在日历 preflight**，不能把它当成 QMT 分钟缓存已被修改的证据。已完成 `0～127` 批不可重做。

针对该实测阻断，下一版本已添加：

1. **仅限读取交易日历的 10054 有界重试（3 次调用 / 两次短暂停顿）**，位于 QMT cache 下载意图写入**之前**；真正 `download_history_data2` **从不自动重复调用**。三次仍断线则失败并报告意图是否存在；不覆盖用户私有回执。
2. `qmt_backtest_catchup.py --action resume`：仍需下载的双重显式授权，但对每个未完成批次先检测真实排他 `attempts/download-*.json`：
   - **批次已有完整覆盖回执**：SHA/Parquet/股票日复核后跳过；
   - **批次有真实历史下载尝试意图且未完成**：只调用 `stage-cache` 从 QMT 缓存复核，**不再调用下载历史接口**；若缓存无法组成有效 1m 就停止人工复核；
   - **批次无下载尝试意图**：才允许首次 `stage` 下载。这个规则允许第 128 批在 10054 日历阻断且确实没有尝试文件时直接续跑至 261，不下载前 128 批。
3. `--action status --use-pinned-plan` 新增 `next_unfinished_batch_download_attempt_exists` 和 `next_unfinished_safe_resume_mode`，只读显示下一个未完成批次究竟该首次下载还是仅缓存恢复，同时检查存在的意图内容是否匹配当前 SHA 股票集和窗口。
4. `run-qmt-backtest-incremental.ps1 -Mode resume -MaxBatches 134` 会先跑 **140 项新编写合成测试（旧版本测试状态不代替本机新测试）**，对首次 262 批做完整原件 SHA 复核，对目前 128 个已完成增量批次再次只读复核，输出下一个未完成批次下载意图状态，再安全续跑余下 134 批。出错立即停止，不擅自重发已尝试的下载。
5. 校验门禁：正式付费 Parquet/H5 和原 240 月库仍保持只读；所有 new-window 记录都只能写入项目私有 work/QMT 本地缓存；回执正确不代表所有股票日和独立 QMT 1d 都齐全。

新源码测试组成：**57 bulk + 17 overlay + 39 catchup + 8 stockday + 19 incremental = 140 项已编写**。**140 项尚未在用户本机回传验证结果**，本轮只能确认先前 127 批次之后第 128 批的 SDK 连接复位；不应误报余下所有批次完成。

## 2026-11-30 Windows 140 套回归暴露的时间命名冲突（已修复，未重新下载）

在固定提交 `5e389dfb14500d40e0ae630e9b7ab656e6e88690` 上，用户 Windows 回传的 **57 项 bulk 合成测试有 2 项失败**（`test_19_daily_valid`、`test_31_qmt_daily_yyyymmdd_index_without_time_column`）；错误在 `normalize_daily` 的 `datetime.combine(day, time(0), CN)`：新增 `import time` 覆盖了 `from datetime import time`，触发 `TypeError: 'module' object is not callable`。Windows 驱动在首个离线测试文件失败时立即退出，**没有进入 2026-11-30 增量批次 status 或 QMT 历史缓存下载**；第 0～127 批已有真实回执依旧不应重做。

修复仅重命名为 `import time as time_module` 与 `pause=time_module.sleep`，保持原 `datetime.time` 的日线时间戳计算不变；两份测试文件里的两处各自 `patch.object(B.time, "sleep")` 均改为 `patch.object(B.time_module, "sleep")`。新增 `test_58_calendar_retry_module_does_not_shadow_datetime_time`，同时验证日线 `normalize_daily` 与日期类型绑定，防止再次静默引入命名覆盖。

新合成测试总计 **58 bulk + 17 overlay + 39 catchup + 8 stockday + 19 incremental = 141 项**。这些新测试**尚未收到 Windows 141/141 PASS**，只可陈述源码已经修复，不可把新的 141 项宣称为已通过。用户可继续使用新的固定代码快照运行 `run-qmt-backtest-incremental.ps1 -Mode resume -MaxBatches 134`：先测试 141 项，再读取最早未完成批次的真实下载尝试凭据；无意图才会首次下载，有意图只读 QMT cache 恢复，历史购买 Parquet/H5 不变。

## 2026-11-30 用户实机完成 11 月 30 日全量 262 批增量

用户提供的完整 Windows 日志（`粘贴的文本 (1)(20261130-145424).txt`）明确确认：

- GitHub HTTPS fetch 已恢复，**141/141 离线测试 PASS**（58 bulk + 17 overlay + 39 catchup + 8 coverage + 19 incremental）。
- 10/14～11/27 **首次历史 262/262 批**由真实 SHA 重新验收：**5,225 个固定证券**，**5,191** 只有已校准分钟分片、**34** 只隔离，**169,886** 完整 1min 股票日，**171,482** QMT 独立日线股票日，**943** 个独立 QMT 日线缺口。34 只隔离均由来源回执判定为 `NO_QUALIFIED_NATIVE_1MIN_STOCKDAYS`，**不是已经证实源文件 SHA 损坏**，其中可能还有长期停牌、退市/特殊状态或缓存源缺失，但不能在未核实上市日历前自行推断。
- 11/28～11/30 的原始 1 日增量计划 SHA `e32173a6460abd2133286a5b22ca63046c7930573cc3d64d8beef5343eed0bea`。本次安全恢复开始时检查 `completed_batches_verified=128/262, next=128, next_batch_previous_download_attempt=False, safe_mode=FIRST_HISTORY_DOWNLOAD_NOT_PREVIOUSLY_ATTEMPTED`。确认上一次 QMT 日历网络 10054 在排他下载意图创建前发生，因此**安全进行第 128 批首次下载**。
- 本次继续完成 **第 128～261 共 134 批（最后第 261 批仅 5 只）**，最终 `completed_batch_indices` 为没有遗漏的 128..261，`cache_download_batches=134`，`cache_only_recovery_batches=0`，`isolated_calibrated_stocks=66`（仅这 134 批新增隔离，不是 11/30 全部隔离股数）。收到 `QMT_NEXT_SESSION_INCREMENTAL_STAGE_FINISHED MODE=resume` 与 `market_files_written=false`。结合前已完成的 128 批，11/30 固定沪深A股 5,225只、**262/262 首轮股票处理批次全部完成**，无 QMT 历史批次重复下载。
- 控制台日志第 254～259 批部分实时行被终端粘贴截断；虽然最终索引全覆盖，**11/30 累计校准股票数、独立日线缺口总数、全部隔离名单**仍必须由用户本机此日期窗口的 262 份 SHA/Parquet 回执只读统计，不能简单把 66 当成本日总隔离数，也不能因 `BATCH_COMPLETE` 称每股票日完整。原始购买 Parquet/H5 和旧物理 240 月仍无授权写入。

### 新阶段：自动选择“下一个已收盘、未处理”的增量窗口

新增 `qmt_backtest_auto_daily.py` 和 `run-qmt-backtest-auto-daily.ps1`，无需每天手工填写 `StartDate/EndDate`：

- `--action plan` 与 PowerShell `-Mode plan` **不连接 QMT、不写缓存、不创建计划**；从不变的原始 SHA 股票计划、旧增量 SHA 日期计划和已完成批次回执推断下一未完成日期窗口，优先恢复 **较早的部分完成窗口**，拒绝手工跳过日期、重叠时间、不可识别计划、后日期窗口掩盖前期未完成数据和未收盘行情。
- 本机 **2026-11-30 晚间**在 11/30 新窗口确认完整后，应输出 `NO_NEW_CLOSED_SESSION`；**2026-12-01 收盘后（保守时间门槛 16:30 北京时间）**，若当天为有效沪深交易日，则下一候选日期是 `2026-12-01～2026-12-01`。节假日只有 QMT 交易日历通过时才建计划，不伪造无效股日。
- 明确 `--action run --download --allow-qmt-cache-mutation` 允许一次完整 262 批（5,225 固定沪深股票快照）。新窗口先作只读 QMT calendar preflight，再写 **私有、不可覆盖**计划及安全 QMT 241 原生 1m/独立 1d/回测校准 1min；遇错误停下；已有历史下载尝试则永远只读 cache 恢复，真正首次下载只针对没意图的批次。旧 11/30 或历史 262 批不会重下。
- PowerShell **只读 `-Mode plan`** 包括第一次的 **156 项已编写但尚未在用户 Windows 验收**合成测试，以及两个已完成窗口的严格 SHA/股日汇总；之后 **`-Mode run`** 路径不再每天昂贵地重跑这 156 项与 2016/2026 历史全量 SHA，而是在每次选择增量日期时校验原始固定计划身份和现有增量窗口/待恢复窗口的 SHA 证据。尚未在 Windows 安装持久任务；推荐先通过新 `-Mode plan`，再决定是否配置 Windows 任务计划程序的每日定时执行，避免未经验证的自动写入。
- 现阶段**只有固定 5,225 沪深快照的增量**：未包含新 IPO、BJ、历史退市完整证券，也尚未正式完成 QMT 原生日线的付费字段校准、BackTestPlatForm 读取联调和未全量分钟股日修复。新离线测试 **141 原测试 + 15 auto-daily 测试 = 156 项已提交，尚待实机通过**。

## 2026-12-01 只读验收：两窗口 SHA 全通过，自动日增量准备

用户 Windows `run-qmt-backtest-auto-daily.ps1 -Mode plan` 回执：

- **156/156** 离线回归已通过（当时固定提交 4e2780e...）。
- **首次 2026-10-14～11-27** 窗口：262/262 批，5,191 个合格股票分钟分片、34 个零合格分钟股日隔离，169,886 原生和已校准 1min 股票日，171,482 个独立 QMT 1d 股票日、943 1d 缺口。
- **2026-11-28～11-30** 窗口：262/262 批，**5,114** 个合格 241 根分钟股日、**111** 个零合格分钟隔离，**5,136** 个独立 QMT 1d 股日、**89** 个 1d 缺口。独立日线数多于合格分钟股日数**22**，不能因此假设那 22 个股票全都因停牌、退市或源损坏，需要基于逐股回执进一步诊断，切勿伪造 241 根分钟线。
- `QMT_AUTO_DAILY.status=NO_NEW_CLOSED_SESSION`，`last_completed_window_end=2026-11-30`：11/30 已处理完成；北京 2026-12-01 16:30 前下一交易日尚未完成收盘。**只读预检没有下载行情或改写购买 Parquet/H5。**

随后的实现阶段：

1. `ParquetLiveSync/qmt_backtest_auto_daily.py` 已支持无日期 `plan` 选择下一已收盘且未覆盖的窗口，`run` 在 QMT 交易日历确认后用独立私有固定计划增量补齐，优先恢复最早未完成窗口，累计校验计划 SHA、股票日和不可变下载意图。前一日期没有全部完成时不得生成更新日期窗口。该设计仍只覆盖原始 5,225 沪深 A 股当前名单快照，不能声明新上市、退市、北交所覆盖。
2. Windows `run-qmt-backtest-auto-daily.ps1` 的只读 `-Mode plan` 执行完整离线回归和 2026-10～11、11/30 两窗口 SHA 验收；每日显式 `-Mode run` 不重复全历史巨量审计，在执行前依然读取不可变计划与必要的未完成日股票证明。新增可选 `-ExpectedCommit` 固定运行代码 SHA，防止任务配置后运行不同提交的代码。
3. 新 `install-qmt-backtest-auto-daily-task.ps1` 是**显式 opt-in** 的 Windows 任务计划程序安装器：默认 `-Mode preview` 不创建任务；只有 `-Mode install -ApproveInstall` 才安装。同一用户交互登录、QMT 客户端已连接时执行；默认北京时间 17:30（换算 Windows 本地时间），拒绝有夏令时的系统以防中国时区时间漂移、不能覆盖同名现有任务、忽略并发触发，并固定安装时代码 SHA。**用户 Windows 的定时任务尚未实际安装；不能虚报每天已自动更新**。
4. 测试新增 `test_16` 与 `test_17` 验证任务安装器默认只读、显式批准、同名拒绝、代码 SHA 校验。累计 **58 bulk + 17 overlay + 39 catchup + 8 coverage + 19 incremental + 17 auto daily = 158 个已编写用例**；新提交的 158 项**尚未得到用户 Windows 实机 PASS**。不启用 GitHub Actions 或第二个常驻服务。

首要下一步应运行新的 `run-qmt-backtest-auto-daily.ps1 -Mode plan` 验收 158 项与 11/30 的 111 只隔离，随后在下一个真实收盘日期可显式 `-Mode run`；需要用户确认后才用任务计划程序永久启用每日 17:30 自动执行。回测平台 VectorBT/quantstats 数据查询适配、QMT 1d 量纲校准、历史 IPO/BJ/退市和这 111 只隔离的专项源分类仍待推进。

## 2026-12-01 最新回归：PowerShell 解析器阻断，未碰 QMT 缓存（已提交修复）

用户 Windows 在固定 `bf889a48229eeb3d007bcfca735a847397d198e0` 运行 `run-qmt-backtest-auto-daily.ps1 -Mode plan` 后报 PowerShell `ParserError UnexpectedToken`，文件第 24 行 `ExpectedCommit -cnotmatch` SHA 正则表达式被截断且缺少右引号；实际 GitHub 文件第 25～75 和第 80～130 行包含两个重复的 `plan` 与结果输出块，且第 76 行才残余旧正则表达式尾巴。这是仓库中 PowerShell 文件本身已被上次变更误合并造成的**语法损坏**，与网络连接、QMT 端点、Parquet 及 Windows 环境无关。该脚本在 PowerShell 加载时就报错，**本轮没有开始新的 158 项测试、没有任何 12/01 历史下载或任务计划安装**；历史 262 批和 11/30 262 批原 SHA 回执未改变。

修复版**完整重建整个 PS 文件**，唯一 `if($ExpectedCommit)` 块里恢复 `'^[0-9a-f]{40}（不可夸大）

- 本机 Windows 此前已验：2026-09-30 购买版 241 根、QMT 2026-11-12 旧物理 240 根、2026-11-13 私有 QMT 21/5215 个股日已恢复并独立核验；该专项已不再是 P0 工作主线。
- `qmt_1m_pipeline.py` 已有历史抓取、按股收据、9/30 校准、批量限额、私有 Parquet 的可复用代码；`update_market.py` / `market_all_cycles.py` 现有正式 240 月和 241 契约保护，不得绕过旧月迁移门禁来强行写正式市场。
- **本分支必须区分**：已提交的新工具代码/离线合成测试、已在用户 Windows 运行的测试、真实 QMT 补源和已供回测的实际数据文件。只有后两项出现相应本机回执后，才报告“历史回填成功”或“回测数据库完成”。
- 新的批量私有入口应默认只读；任何 `--stage` 写本项目私有目录而不是 `D:/stock`。使用 QMT API 只会变更用户自己客户端缓存，不能承诺 QMT 自身日志/缓存绝对零副作用。
` 固定提交格式校验、Git HEAD 一致性验证；`if($Mode -eq 'plan')` 与结果输出只各保留一份。仍为默认 `-Mode plan` 只读，在测试、两窗口 SHA 核验、下一窗口只读计划前绝不下载行情，不安装计划任务；`-Mode run` 仍是明确的缓存写入授权。避免复发，新增 Windows 原生 `[System.Management.Automation.Language.Parser]::ParseFile` 回归用例，实际解析 `run-qmt-backtest-auto-daily.ps1` 和 `install-qmt-backtest-auto-daily-task.ps1`，不能再靠简单字符串搜索替代真正的 PS 语法检查。另断言 `plan` 分支和结束标记只出现一次，提交 SHA 正则完整。

新的测试计数是 **58 bulk + 17 overlay + 39 catchup + 8 coverage + 19 incremental + 18 auto daily = 159 项已提交，尚待用户 Windows 159/159 实机通过**；此前 **156/156 PASS** 只适用于旧版本，不能宣称新版本通过。下一次运行应在 PowerShell 外层先调用 `Parser.ParseFile` 对目标脚本做不执行解析门禁，然后执行 `-Mode plan -ExpectedCommit <固定SHA>`。即使失败也必须禁止 `-Mode run` 和定时计划注册，不清理/覆盖任何原始回执。

## 5. 已有证据 / 本轮交付状态（不可夸大）

- 本机 Windows 此前已验：2026-09-30 购买版 241 根、QMT 2026-11-12 旧物理 240 根、2026-11-13 私有 QMT 21/5215 个股日已恢复并独立核验；该专项已不再是 P0 工作主线。
- `qmt_1m_pipeline.py` 已有历史抓取、按股收据、9/30 校准、批量限额、私有 Parquet 的可复用代码；`update_market.py` / `market_all_cycles.py` 现有正式 240 月和 241 契约保护，不得绕过旧月迁移门禁来强行写正式市场。
- **本分支必须区分**：已提交的新工具代码/离线合成测试、已在用户 Windows 运行的测试、真实 QMT 补源和已供回测的实际数据文件。只有后两项出现相应本机回执后，才报告“历史回填成功”或“回测数据库完成”。
- 新的批量私有入口应默认只读；任何 `--stage` 写本项目私有目录而不是 `D:/stock`。使用 QMT API 只会变更用户自己客户端缓存，不能承诺 QMT 自身日志/缓存绝对零副作用。


## 2026-12-01：按唯一 241 物理 Parquet 目标启动安全修复（未执行生产替换）

用户实机明确统计真实 `D:/stock/AllCycleAStockData/1min`：2026-09 共 118,454 个股票日，**241=118,454 / 240=0 / 全部有09:30**；2026-10 共 89,980 股票日，**240=89,980 / 241=0 / 无09:30**；2026-11 共 99,098 股票日，**240=99,098 / 241=0 / 无09:30**。这比之前的有限 09/30 样本更强地证明 2026-09 原购买 Parquet 的 241 口径以及 10/11 旧月的 240 口径。用户已经将 Windows `AStockDataTools-ParquetLiveSync` 禁用，返回 `Disabled`。代码仓库不可替代本机任务状态核对。

已经存在的 241 入库引擎修正（`update_market.normal_qmt_day` / `market_month_storage.adapt_native_241_private` / `market_derived_cycles.aggregate_stock_day`）以购入 241 格点为准；但现存 10/11 旧月账本不允许就地追加或误当作 241。新增下列实际代码：

1. `ParquetLiveSync/install-schedule.ps1`：**Install** 时若看到 2026-10/11 物理分钟月文件，而正式 `market_update/commits.json` 缺失或对应月份没有 `purchased_241_opening_plus_240_end_v2` 契约，立即抛出 `MARKET_SCHEDULE_PAID_241_MIGRATION_REQUIRED_MONTH_...`，不能复活错误 20:05 任务；Status/Remove 不变，只有一个原有任务。模拟调度测试补充旧月阻断场景。
2. `ParquetLiveSync/paid241_repair_inventory_readonly.py`：针对 10、11 月**真实 240 物理文件 + 原正式提交 SHA/日期/每股240准确格点**，与旧 SHA 固定的 10/14–11/12 私有 QMT 241 月桥接和新增校准 241 QMT overlay 的每文件 SHA+完整 241 网格（含09:30）逐股日交集，输出按日来源覆盖、双来源待值比较和真实未覆盖股日；原旧物理 SHA 扫描前后复验。10/01–13 的原有购买/H5基线**暂未算作 241 来源**，不能从没有审计过的旧240记录自动认定补全。无下载，无补零、无写入、无迁移 Apply，永远标记 `physical_month_replacement_authorized=false`。
3. `tests/test_paid241_repair_inventory_readonly.py`：新增 12 个合成格点和缺口、重复键、二重来源、非生产写入门控测试。旧 `test_install_schedule_mock.ps1` 新增原月存在则不能重装场景；不是对真实 Windows 数据的验收。

目前任何 241 私有来源即使覆盖 100%，仍需按股票日将 QMT 241（独立09:30及六字段量纲）与已独立认证的官方DAY、原购买付费9月时间/数量单位、旧240折叠内存视图差异核对，处理两个来源重叠，不允许从240虚构09:30。形成完整候选并备份旧 SHA 月后才可设计原子切换与回滚，且随后重新核算派生八周期。**本阶段在 GitHub 改代码，未运行 Windows 合成测试或本地数据源清单，未完成 10/11 物理修复，原定时任务仍保持禁用。**

### Windows 唯一的下一阶段验收入口

在独立固定 SHA worktree 运行新 12 项及单任务安装 mock，再运行只读真实来源清单。真实源路径是主仓库的 `ParquetLiveSync/work`，不能错误地指向 detached worktree 的空目录。需要从结果明确逐月 `missing_real_241_stockdays` 和 `double_source_stockdays_require_value_comparison`，再决定每股缺源补取与候选物理月构建。不可把完成清单审计等同于生产 Parquet 已被修复。



## 2026-12-01 用户 Windows 原月 / QMT 241 来源真实只读库存结果

用户执行代码固定 SHA `10624e9975e1f1292b4d0ab897483246c36380ef`，Clash 127.0.0.1:7890 GitHub fetch 成功，12/12 `test_paid241_repair_inventory_readonly` PASS，20:05 mocked schedule install guard PASS（其日志 `MARKET_2005_INSTALLED` 仅为**mock**，不代表 Windows 任务被启用）。真实数据仅做只读库存：

| 月份 | SHA-authenticated old physical 240 股票日 | 241来源并集 | 缺真实241来源候选 | 两份241重叠待六字段数值比较 |
|---|---:|---:|---:|---:|
| 2026-10 | 89,980 | 67,789 | 22,191 | 66,825 |
| 2026-11 | 99,098 | 98,623 | 475 | 46,210 |
| 合计 | **189,078** | **166,412** | **22,666** | **113,035** |

- 10 月 22,191 个缺口全在 **10/08（5546）、10/09（5547）、10/12（5549）、10/13（5549）**。它们属于早期 ASOF_20261013 原基线源窗口，目前新 QMT 241 两种 SHA 源均没有覆盖。**先核查原 source_class: purchased_original/H5_only_verified_complete_stockday，不能自动认为这些是“QMT下载失败”，也不能把原240记录补造独立09:30。** 10/14–10/30 的全部 67,789 个旧股日均有 QMT SHA/网格241候选，重叠 66,825 个股日仍须逐项值比较。
- 11 月旧物理 99,098 个股票日，新 241 候选并集覆盖 98,623 个；**475 个缺源**仍待精确逐日/逐股票恢复。11/02–11/12 的旧股票日全有 241 候选，且有 46,210 个 stock-days 的两来源重叠。新的大批量来源不是与旧 240 来源一样的日线独立认证。
- 2026-10 原文件 SHA `ca56f61861136577c18de7ad8ad2caa0c32d8f2bf171c08fe7d049bd980e3b48`；2026-11 原文件 SHA `2a04ebf7ab69002834ba48a20208d4db1c8c247caf2f6b4a40808565a6990c82`。写入前必须重新在本机校验 SHA；如果用户此后手动改了正式数据，不得继续沿用这些旧散列。
- 本次用户粘贴的每日详情在 11/13 一行有明显文本截断（JSON 无法解析），还有 11/16–11/18 日详情未出现在展示的日志内，不能据此推导这些日期的精确缺口；两个月的月度 JSON 记录完整可解析，以上合计以月度记录为准。
- `source_grid_and_sha_verified=true` 只是两个来源文件 SHA/完整 241 格点核查，**不是六字段彼此相等，也不是独立官方DAY认证**；全体未具备生产替换授权，`market_files_written=false`。用户原 20:05 任务保持 Disabled，不新增其他任务。

### 下一阶段新增的 241/241 同股票日六字段只读比对

新增 `ParquetLiveSync/audit_paid241_overlap_values_readonly.py`。对用户指定证券，分别使用原**已固定SHA**的 Oct/Nov 私有241月桥接与独立 bulk overlay 校准241分片；每次读取期间检查 SHA、回执、row group 逻辑 SHA、每股每日精确 09:30~15:00 241 时间键，逐分钟比较 `open/high/low/close/volume/amount`，仅输出各字段不一致分钟**数量**，不输出实际价格或成交量。默认 3 个购买校准锚点股票，每月最多 12 个重叠股票日；`--max-stockdays 0` 才对这些指定股票的所有重叠日期进行审计。代码不存在生产 `--apply`、不存在 QMT 历史下载/市场写入；即使 0 差异也不能冒充独立日线或付费源业务口径证明。

新增 `tests/test_audit_paid241_overlap_values_readonly.py`（10 个纯合成测试：0930量额差、非有限价量、假241、分钟位移、混合证券、数值严格容差、拒绝生产Apply）。截至新提交：**新 10 项未在用户 Windows 跑，241/241 实盘数值对账尚未运行，正式 240 月依然没有动**。等同一候选源确实存在且通过数值核查，再按完整月全部 241 可获得的条件设计原物理月 SHA 绑定替换；先解决 22,666 个缺口，不得只把 166,412 个有来源股日替换进同一个混合240/241月。



## 2026-12-01：241 对 241 实盘 24 股票日数值试点 PASS，早期基线修复分流与三市场缺口统计

用户 Windows 固定 `1261a8afb46a85c1447e95fcb54e77e19f546ed2` 成功完成：`test_audit_paid241_overlap_values_readonly.py` **10/10 PASS**。真实只读独立 QMT SHA 锚月 241 与新批量校准 overlay 241，在 **2026-10 的 12 股日与 2026-11 的 12 股日**共 **24 股日**的 6 字段逐根容差差异计数全零：`open/high/low/close/volume/amount=0`。但旧试点限制是**每月总共12股日**，导致 10 月仅选到 SH600000，11 月选 SH600000+SZ000001，并没有覆盖 SH688001。新代码修复选择偏差，改为**每只股票、每个月最多12股日**，下一次可同时审计三类锚点，而不是误称原 24 股日已证明三类。

新增不写正式盘的代码：
- `audit_paid241_oct_prefix_baseline_readonly.py`：只读 10/08,09,12,13 的 SHA 绑定正式旧 240 月 + 原 `ASOF_20261013` source manifest 对应的购买原件/H5 私有片段，逐 stock-day 分型为真实 241、真实 240、源缺失、残缺，报告 09:30 是否独立及 SH/SZ/BJ 证券分类。不会从旧 240 合成独立 09:30，也没有 QMT 历史下载。部分购买来源只能核对 stat，故即使源241格点完整也还须进一步值/来源认证。新增 **8 个合成测试**，尚未 Windows 验收。
- `paid241_repair_inventory_readonly.summary`：将 2026-10/11 **真正缺失的 241 候选股日**精确按 SH/SZ/BJ 分类，避免把缺校准的北交所股票直接填入已认证 SH/SZ/科创板类别。新增 **2 个合成测试**，该专项从 12 增至14，尚未 Windows 再验收。
- `audit_paid241_overlap_values_readonly.py`：试点改按证券逐月均衡抽查，新增 **2 个合成测试**，该专项从10增至12，尚未 Windows 再验收。

用户已反馈实机 `10/10` 与24股日一致，但**未**报告新 14+8+12 =34 项代码测试实机结果、早期 ASOF 实测结果，亦尚未证明 113,035 个所有重叠股日都一致。它们不能被推断 PASS。正式两个旧月备份未建、241候选全量未齐、物理替换未开始。真实 20:05 Windows task 自用户禁用后未操作；mock 中的安装输出不代表实际已启动。PR保持 Draft。

下一步本机只读实测：上述三类专项测试 + 10/08~13 baseline 源格点审计 + 三类锚点 241/241 全部重叠股票日六字段对账（仅3个证券，不是全市场）；再按 SH/SZ/BJ 已证实的缺口分布设计 QMT补源，不要在独立09:30不足时强制写入正式 Parquet。原始 SHA 一旦漂移必须阻断。

### 2026-12-01 同轮安全修订：ASOF实际私有目录与均衡抽样

早期10月 `audit_paid241_oct_prefix_baseline_readonly.py` 使用新增的**必填** `--main-repo D:\\ChatGPT\\AStockDataTools`；不能从 detached worktree 的空 `H5ParquetReconciler/work` 假定源不存在。验证真实主仓库 ASOF_20261013 的 manifest SHA 与来源类别；purchased_original 用正式 manifest 指定 stat，h5_only_verified_complete_stockday 用 SHA，逐 rowgroup 只读 10/08..13 时钟键。添加单独的失败门控测试：真实 main-repo 根不存在/manifest缺失即报错，不能当作“全部源缺失”。早期专项由8变 **9** 项，尚待 Windows 实跑。

对重叠 SHA QMT 两源的 241/241 六字段比较，修复了原12股日/月按列表顺序偏向 SH600000：现在 `--max-stockdays 12` 表示**每只股票每个月最多12日**，默认3锚点 6 字段可同时覆盖 SH_OTHER/SZ/STAR；`0` 表示三只指定股票每月全部重叠日期。新增2项合成检查，新专项共 **12** 项，尚待 Windows 实跑。库存市场缺口分类专项现在 **14** 项；三专项共 **35** 项。原先用户已通过的10项单元测试、24股日真实零差异仍有效，不能算作这35项已过。

所有本次新代码仍为只读，定时任务已由用户禁用但没有自动重启，正式月Parquet没有动。后续实测一律固定Git SHA，先跑35项再运行原基线四日库存/三锚点所有交集/SH-SZ-BJ缺口分类。

## 2026-12-01：不再反复只读普查，新增“只补缺口”的真实 241 缓存私有恢复入口

用户 Windows 固定 SHA `eb7eed7496862e59641219bbfe65a108374c19a4` 已实际验证：

- 14+9+12=**35/35** 合成测试通过；`REPAIR_PHASE2_RESULTS OCT_BASELINE=0 OVERLAP_VALUES=0 INVENTORY=0`。原正式 2026-10/11 月 SHA 与账本核验未漂移。
- 2026-10-08/09/12/13 原 **ASOF_20261013** 来源的 **22,191 股票日全为240根**，无任何独立09:30；SH=9258，SZ=11577，BJ=1356；无完整241、残缺、重复或没有源的股票日。不能直接拿 ASOF 旧240“补”独立09:30。
- SH600000、SZ000001、SH688001 三个购买版校准类别的两套 241 候选，10月39+11月27=**66股票日**六字段每分钟差异全0。是小范围三类别实测，不意味着113035重叠股日全市场完全一致。
- 11月现存缺口**475股票日**（SH171、SZ304），不是BJ问题；11/13余82股日，其余主要为少量股票跨多个交易日反复不在既有bulk overlay中。继续避免不必要的全市场重下载。

**新增可执行代码（还未在用户实机测试/运行）：**

1. `paid241_nov_missing_cache_stage.py`：从 SHA-pinned 11月旧240物理月、既有校准241桥接、已有bulk overlay的真实股票日集合，准确选择仅缺失的11月沪深股票日，按日期及每批<=20只分组。显式 `--action cache-stage` 时只调用 QMT `get_market_data_ex` 读取**当前**缓存，不调用历史下载；仅当某股票日所有241分钟真实存在且OHLCVA满足既有合法性门，使用项目原有 `B.save_private` + `O.build` 保存独占SHA回执的原生241及购买校准私有候选。无行/残缺严格不写伪空收据，可供之后单独下载补源；重跑先重新计算缺口，不接受非零旧批次偏移。正式月、正式 ledger/H5 不写。
2. `paid241_oct_early_missing_cache_stage.py`：同样精确选取10/08,09,12,13原 ASOF 240 的**SH/SZ**缺口，用仅在指定 `historical_gap_repair=True` 的早期十月四日例外读取QMT完整241并私有校准；`qmt_backtest_bulk_private.requested_window` 的原日常最早10/14默认**完全不变**，且例外不可能把10/07或10/14与历史窗口混合；`qmt_backtest_calibrated_overlay._validate_paid_minute` 的默认cutover行为亦不变。BJ **1356股票日明确隔离**，因为只有SZ/SH/科创板三个已量测校准锚点，没有BJ来源单位认证。不能错误把BJ归为SH_OTHER。
3. 两套共**25项新合成测试**（Nov13 + Oct12）待用户Windows实测。还应跑原 `test_qmt_backtest_bulk_private.py`、`test_qmt_backtest_calibrated_overlay.py` 两套老回归，因为本阶段小范围新增显式历史窗口旗标。代码默认 `plan` 完全不请求QMT/不写任何东西。带 `--action cache-stage` 则**只写当前仓库私有 `ParquetLiveSync/work/qmt_backtest_bulk/shards` 与 `overlay` 的新候选**，不写正式 Parquet/H5；是唯一241正式库修复的临时候选，不建立额外长期生产数据库。取得241时间格不等于已做独立DAY/原购买源每股票价值认证。

迁移真正规划：如果这轮缓存命中，重新运行 `paid241_repair_inventory_readonly.py` 查看 475+20835 SH/SZ 缺口减少多少；剩下的SH/SZ依原旧月股票/日名单**定点**QMT API历史补取，须先独立登记QMT缓存预镜像/失败重试策略；BJ先取得原购买BJ 241锚点的数值量纲验收，否则不能自动入库。只有所有原旧股日全241、六字段/正式DAY校验、派生周期校验、原月备份+回滚与事务替换测试完成才允许原物理240月改为241。现阶段两原月 SHA仍未写，20:05任务 Disabled。



## 2026-12-01 晚间第三阶段：11 月缺口彻底补齐，开始完整私有候选月构建与 10/08 单次实测下载

用户本机运行 `4407dbf09f09e0b7ec91676526688922ab40b725`，实测 **13+12+58+17=100/100** 回归 PASS；真正调用QMT既有本地缓存（没有 history download），输出：`NOV_CACHE_RECOVERY_RESULT.new_private_241_stockdays=475`，`incomplete_or_empty_QMT_cache_stockdays=0`，`isolated_private_source_stockdays=0`，随后重新扫描 SHA/所有241时间网格得到：

| 月份 | 正式旧240股日 | 真实241候选覆盖 | 缺真实241来源 |
|---|---:|---:|---:|
| 2026-10（旧截止10/30） | 89980 | 67789 | **22191**（10/08..13） |
| 2026-11（旧截止11/26） | 99098 | **99098** | **0** |

11 月 QMT overlay 覆盖 `98358` 股日，老桥接仍有 `46950`，并集 `99098`；此前 11/13..26 的 475 个真正缺源已被私人 SHA 回执恢复、独立09:30真实存在。11/13 到 26 QMT 缓存完全命中，**不得重复下载**；10 月早期只读既有缓存试点 200 股日，`new_private_241_stockdays=0`、200 未命中，不是原来的 22,191 已解决。10 月 BJ 1356 仍无 paid-BJ 校准，不可并入SH。

本轮新实际代码（未在用户Windows跑过新回归/构建）：

1. `build_paid241_nov_private_candidate.py`：正式旧11月240物理 SHA=`2a04ebf7ab69002834ba48a20208d4db1c8c247caf2f6b4a40808565a6990c82` 与老ledger/99,098股日严格约束；早11/02..12用旧固定 SHA QMT241 bridge（46,950 股日），晚11/13..26用已追加475股日的已校准 bulk overlay，保证**每个旧股日单一的241来源**，禁止旧240行或缺空伪造；所有来源/rowgroups SHA、每个格点、OHLCVA几何、总股票日99,098、总行数23,882,618校验后写入 `ParquetLiveSync/work/qmt_backtest_bulk/repair_241_month/2026-11.parquet` + 独占SHA回执，不写正式 D:\\stock 月库。新 **14项纯模拟/小Parquet单元测试**等待 Windows 真测；输出所覆盖的最后旧正式日期，**11/27、11/30及12/1不包括在99,098个旧股日里**，应在修复后由统一241日增量补齐，不能把旧全覆盖说成完整至今天。
2. `paid241_oct_guarded_download_pilot.py`：10/08原ASOF240没有独立09:30且QMT现缓存没有真实241，新增一次严格缩窄的**真实QMT历史下载试点**，自动从尚缺的SH选10股日、SZ选10股日，跳过BJ与已成功241的股日。默认 `plan` 不请求QMT，不改任何缓存。只有 `--action one-download --download --allow-qmt-cache-mutation` 三个显式条件都满足，且确认10/08 QMT交易日及旧月 SHA、已封存购买校准后，才先在 `qmt_backtest_bulk/repair_241_attempts/oct8-20stocks-shsz-241-once.json` **独占写入固定身份尝试证明**，再调用一次QMT `download_history_data2`，随后通过现有 N.cache_one 只私有保存真实241。若QMT SDK错误/返回240或169，不自动重复下载，也不能写伪通过收据。风险仅 QMT 自身历史缓存被SDK更新，绝不写正式 Parquet。新增 **11项模拟测试**待实机运行；若试点连真实09:30都缺，不能盲目对全市场1000批历史重下。
3. 尚待：11月候选真正物理生成与独立DAY/派生5/15/30/60一致性测试、备份/事务替换与回滚路径；10月早期QMT试点、北交所独立购买数据241校准、四日20,835沪深股日定点补源、最后 11/27/30 及12/01增量追上今天。禁止在任何一个门未通过前恢复20:05任务或覆盖正式月。PR继续 Draft。


## 2026-12-02: 10/08 first 20-stock pilot verified; targeted four-session bulk recovery

Owner Windows `95e958914f21c52c01792521c72e78dab3e1cb3d`: 14/14 pilot recovery regressions PASS, prior attempt's exact 20 stockdays (10 SH, 10 SZ) already SHA/grid covered, no re-download, no incomplete or isolated results. This confirms real October 8 241-bar availability for those 20. Based on prior inventory, estimated remaining SH/SZ missing stockdays 20,815 and BJ 1,356, total 22,171; final re-inventory required. November's 23,882,618-row original-stockday candidate SHA `c778e6c38dd3b8709f5d3190f64651db2dd17917e7ba95ed4abac12281a95473` already verified; no need to rebuild.

New `paid241_oct_bulk_gap_repair.py` groups exact missing stockdays across the four sessions 10/08, 09, 12, 13 into contiguous per-stock trading-date runs, batches <=20 securities. Before network mutation it verifies original old month, existing 241 sources and prior 20-stock pilot, then validates QMT calendar for each requested range. Each download has an exclusive immutable prior-attempt record; subsequent invocations subtract attempted keys from fresh download scope even if batch grouping changes, and read their still-uncovered keys from cache only. Genuine complete 241 stockdays go through already-tested private stage and paid calibration, no 240 fallback. Stops on a fresh batch with zero successful recoveries, no automatic re-download. No formal market/H5 writes, no schedule changes. Explicit resume download flags mutate QMT's own cache (not a backup of the entire QMT cache). Eight new offline regression cases added but NOT executed on owner Windows yet. One run with max-batches 1200 covers at most all currently planned groups (the exact plan size is emitted), with final inventory separate. This is not a BJ calibration, physical apply, higher-cycle reconciliation or end-to-current-day catchup. Keep original task disabled.

## 2026-12-03: final Oct 1,367 remaining source keys; independent BJ gate and exact SZ retries

Owner Windows resume on c55f58c: 146 previously uncovered SH/SZ stockdays recovered from existing cache (142 on Oct8, one Oct9 and three other dates). Final actual SHA/grid inventory succeeded even though bulk returned 3 after a fresh two-stock Oct12/13 group yielded zero. Oct 89,980 old stockdays, 88,613 real candidate union, 1,367 gaps = BJ 1,356 + SZ 11; SH 39,353/39,353, SZ 49,260/49,271. Nov 99,098/99,098. Original Oct SHA ca56f61861136577c18de7ad8ad2caa0c32d8f2bf171c08fe7d049bd980e3b48 remains verified. Four SZ301139 stockdays have invalid QMT OHLC; SZ000582 and SZ002667 each Oct12/13 incomplete; three other exact stockdays must be derived from current key sets, not guessed. No formal writes or schedule enable. Overall source union 187,711/189,078.

Added explicit BJ-only flag for the existing paid overlap fitting function (normal three-category default unchanged), separate `paid241_bj_calibration.py` with original Sep30 paid file SHA verification, automatic selection of up to eight active full-241 reference securities, minimum three distinct agreeing real QMT anchor gates, exact 241 zero offset, price fit >= .91, volume/amount factors independently measured and inlier gates. Separate immutable BJ calibration receipt does not invalidate prior SH/SZ overlay receipts. Inventory dispatches BJ overlay receipts to this separate factor/SHA gate only. `paid241_oct_tail_repair.py` recomputes exact gaps once, processes SZ one stock/day at a time cache-first then at most one new targeted download per key if incomplete or invalid price; no synthetic correction. BJ cache-first stage then bounded exact missing grouped requests ONLY when independent anchors pass; circuit breaker after three zero-recovery fresh BJ batches. Fixed exclusive per-attempt intents before each QMT SDK mutation, no automatic redownload of attempted tail keys. New nine offline regressions are committed but not yet executed on owner Windows. Existing 240 official monthly files, H5, derived cycles, 20:05 task are not modified. QMT SDK cache may be modified by explicitly flagged requests; no full cache backup. Need actual BJ anchor evidence and final residual inventory before a complete Oct candidate; Nov candidate remains sealed, not yet formally applied. No claim that all old stockdays match independent DAY values or that catch-up through Dec3 is complete.

## 2026-12-03 evening: SZ 7/11 recovered, BJ reference fallback, November backup preparation

Owner Windows a8382a5: 9+14+17=40/40 tests passed, 7 SZ stockdays genuinely recovered; 4 residual keys all SZ301139, Oct8/9/12/13, rejected for nonpositive QMT OHLC. BJ calibration was stopped before BJ download because exact requested codes did not occur in Sep30 purchased reference (no evidence that the absence was caused by any particular renumbering). Oct 88,620/89,980 stockdays with verified candidate source; 1,360 remaining = BJ 1,356 + SZ 4. Nov remains 99,098/99,098, overall 187,718/189,078. Existing formal data and original 20:05 task unchanged.

BJ calibration now preserves the direct paid-241 route where possible; if no adequate exact-symbol purchased anchors, use same-symbol original SHA-pinned Oct8 240 file ONLY for non-opening price/time/unit alignment (239 overlapping keys, excludes 09:30 and 09:31), with at least three distinct agreeing anchors and real 241 QMT bars. This is not independent paid 241 auction proof; no guessed symbol mapping and no fabricated opening. Separate BJ receipt identifies reference type and old October SHA. No automatic download of already attempted tail or anchor keys. Raw residual SZ price diagnostics emit exact bad native timestamps/values without editing. Added two tail regressions.

New prepare_paid241_nov_replacement.py reuses sealed Nov candidate c778e6c38dd3b8709f5d3190f64651db2dd17917e7ba95ed4abac12281a95473, validates exact original stockday keys against the old ledger, compares every candidate stockday to current formal DAY Parquet via existing updater gate, reports nonpasses and examples, and creates SHA-verified byte copies of old 240 monthly file and commits ledger. A formal DAY file is not claimed independently certified. No physical replacement, no derived cycle rebuild, no H5 or schedule changes. Eight new synthetic tests, plus two additional tail tests, awaiting owner Windows execution; actual backup creation and DAY comparison are NOT yet performed. Subsequent migration must account for real differences, retain unresolved stockdays, reconcile four derived minute cycles and catch up beyond Nov26. No more full-market downloads.

## 2026-12-06: BJ 1,349/1,356 recovered; November all 317 discrepancies classified; physical migration implementation

Actual Windows 0178e8d: 17/17 tests pass. Independent BJ same-symbol 239 non-opening overlap calibration sealed SHA 79ab127bcce0c2173cec17f4e2d6e67710a8c62a8507b3a044c58608acaf98b2, volume ×1, amount ×1, offset 0. 1,349/1,356 BJ stockdays accepted. Residual 7 BJ keys (Oct8 920088/920445/920701/920957/920992, Oct9 920021/920779) and four SZ301139 zero-price stockdays. 189,067/189,078 original Oct/Nov stockdays covered by reported real sources, pending physical migration verification. Nov full exception manifest SHA 940a2b14c3d3d4f2ae324fd6491ce557563f87eb7d1aad590320ccffcdccfa9a: all 317 exceptions ZERO_TURNOVER_QUOTE_ONLY, 98,781 strict passes; formal DAY is reference, not independently certified. Existing November backups created, original files unchanged.

New build_paid241_oct_private_candidate.py attempts only seven residual BJ keys from existing QMT cache, then builds actual complete original-stockday October candidate: deterministic pinned bridge priority, calibrated overlay including BJ separate factors, exact 240 original data for at most the 11 named unresolved exceptions; explicit exception manifest and row count, no fabricated opening, no formal write. New migrate_paid241_nov.py uses pinned candidate, manifest, DAY, original ledger and backup identities; builds four real derived periods with established purchase rules, preserves unrelated higher-period keys, backs up all affected files and ledgers, commits five physical monthly files and ledger/rules files with per-file atomic rename and durable resume journal under original exclusive writer lock. This is NOT an atomic multi-file transaction; no concurrent updater/consumer during swaps, scheduler remains disabled. No DAY/week/month/H5 writes. Four new synthetic tests committed, NOT yet executed on owner Windows. The November migration has NOT been applied; October private candidate not yet generated. October mixed-grid exception handling for formal install and future daily update remains necessary, plus 11/27–12/04 catch-up. No blanket claim of 100% native 241 coverage.

## 2026-12-06 21:28: November five-minute-period physical migration committed; October exact five exceptions cutover

Owner Windows a026cf8: 4/4 migration tests PASS. Six of seven remaining BJ cache keys recovered, no history redownload. Oct private candidate sealed SHA f774b5f9c20086a949cf4271c5417229dc02a03ca3eaab91a147c0023bd98837: 89,980 original stockdays, 89,975 real 241 stockdays, five unchanged original 240 exceptions (BJ920088 Oct8; SZ301139 Oct8/9/12/13), 21,685,175 total rows. Nov physical journal completed all five monthly Parquets plus minute/derived ledgers: 1m 23,882,618; 5m 4,756,704; 15m 1,585,568; 30m 792,784; 60m 396,392; no unrelated rows; no schedule changes. Original stockday 241-source coverage 189,073/189,078. No November27/30 or December1–4 catchup yet.

New migrate_paid241_oct.py pins actual October candidate/old SHA, verifies all six original values and timestamps on five retained exceptions, verifies completed November physical journal, rebuilds repaired October 241-derived four periods with existing purchased calibration, preserves original higher-cycle rows for those five and unrelated keys, backups and resumable per-file atomic swaps. Separate immutable October-specific mixed-grid ledger contract recognizes exactly five named exceptions; never opens generic 240 admission for future days. Existing bootstrap and one original 20:05 installer recognize only that historical contract. BJ sealed calibration can read the pinned old October backup after formal migration; new daily path includes BJ when present in official DAY, uses explicit independent volume/amount x1 and zero offset, cache-first minute acquisition and same strict OHLCVA/day gate with narrow proven zero-turnover-quote-only exception, retains all real minute prices. Daily derived cycles include admitted BJ, no SH fallback, and actual verified trading calendar prevents skipping missing earlier DAY source. Seven added synthetic tests committed, NOT yet run on owner Windows. Need actual Oct apply, guarded canonical checkout deployment (no force), and actual eight-cycle catchup through Dec4 before schedule resume. Original month universe was SH/SZ after Oct13; this migration preserves original stockdays and does NOT prove historical BJ coverage for Oct14–Nov26. New BJ daily route has not yet been exercised on owner Windows. No H5 mutation.
