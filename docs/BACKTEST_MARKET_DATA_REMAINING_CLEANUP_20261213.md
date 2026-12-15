# 2026-12-13 回到正式行情清洗主线

用户要求先核查 AStockDataTools，而不是继续扩展 BackTestPlatForm。回测双证券公司行为验收已经完成，暂停该分支后续开发。正式 Parquet 为当前消费主路径；不把回测数据读取通过等同于全量行情清洗完成。

## 已知本机记录及未完成范围

- 2011–2025 年 PR125/127 冻结样本 34,082 个历史日线缺口键已完成证据分类：公告/严格非交易 16,882，退市佐证 15,469，较弱停牌线索 1,691，冲突/未知 40。确认真实成交缺失数量仍为 null，不得等同于零或虚构补齐。停止全历史重复审计，保留未知及缺价禁止成交语义。
- 2026-12-08 初次 exact closeout 7,226 股票日，其中 10 月 4,163 已有私有真实241候选。随后精确五周期事务正式提交 4,163，rebase 后历史记录显示 3,063 剩余（10月413、11月2650）。旧记录中按类别的推导为开盘价冲突278、极值冲突90、QMT日期不可用2641、网格不完整54；尚须按当前 SHA 绑定报告确认，不能把旧统计当作当前实盘状态。首轮合格 QMT 任务队列已耗尽，不再次批量下载。
- 2026-12-10 SZ300462 新增317条五周期记录的精确事务已经验收，12月10日股票日5579/5579。每日任务 Ready 不证明以后每次执行成功。12月13日为周日，下一次状态核查的目标为最近交易日2026-12-11；使用已存在的 market_existing_day_verification.py 核对最新六个日内/日线文件、周/月收盘标签、SHA、原始当日回执及派生源关系；如目标尚未提交则如实失败，不自动触发补采。H5 镜像及完整历史的价格量纲、复权口径没有全量清洗认证。
- 旧历史分钟 probe 明确传入 allow_zero_turnover_quote_only=False，而 12月10日已通过窄开盘报价例外的部署与单股补丁验收。这是当前可复用、值得定向检查的真实修复机会。

## 新入口及边界

`recheck_exact_open_conflicts.py` 在现有 closeout 分类算法上提取当前报告严格绑定的精确键，不变更原算法。仅选择 OPEN_PRICE_CONFLICT，排除已提交、日期不可用、残缺、极值及证据冲突。每次单月最多30个股票日；优先小批20个，不重试已有相同输入 SHA 与部署门禁 SHA 的记录。只读正式文件及现有QMT行情接口，不调用历史下载、不得填补缺行。绑定实际部署的 update_market.py SHA d1f57a8b99ba2ae2fecd80c8be0b01bf7bbc50ee4df68ca301e653d1c104efaf；绑定现行 day/1min 文件和台账 SHA、已有校准及报告；复现旧严格门禁开盘冲突，再要求真实第一笔成交开盘与官方DAY相符的窄 advisory ZERO_TURNOVER_OPEN_WITH_OFFICIAL_TERMINAL_CLOSE，最后独立执行 first_traded_open=True 的严格复核。一般零成交极值例外不得借此进入。实际缓存取不到、严格规则已改变、其他任何冲突仍保持未解决。使用正式写入锁及北京时间19:25–21:30日更优先门禁，不主动停用计划任务。

输出 OPEN_CONFLICT_RECHECK_PLAN / KEY / RESULT；实际通过仅写入主项目私有 work/backtest_targeted_repair/open-conflict-recheck-*/ 下的候选241分钟Parquet及回执。绝不自动修改正式行情或原回执，候选不是正式提交；下一阶段在证据存在时独立验证五周期聚合与冲突后再设计补丁事务。原历史分类尚不自动升级，避免新候选与旧冲突回执混淆。新增4项测试、原 closeout 2项测试均待 Windows 验收。此次代码提交没有读取本机真实行情或完成任何实际修复，下一步以用户本机输出为依据。

## 2026-12-13 实机验证与下一步

固定提交 d627ac750fd2c428e891b81f0083e01f1bd917cf：4项定向复查测试、2项原 closeout 测试全部通过。12月12日20:05 scheduled receipt 为 PARTIAL，五阶段全部执行结束、errors为空，任务Ready；尚未查看 receipt.validation.sections，不能把整个 PARTIAL 唯一归因为行情。12月11日目标已做正式八周期只读验证：day、1/5/15/30/60min 均至12月11日，week至12月11日，month至11月30日，八个物理文件SHA与账本一致，派生分钟源SHA对齐，当前目标原始回执SHA 63895e2e5848516dd66ea36fe0b01c33eb67bdd4733b26d36ff61fe56ce5e800，接收5577/5578，隔离1，cross_validation=UNVERIFIED。隔离代码及原因尚未收到，先读原始 daily/2026-12-11.json 的 quarantined 字段，并查看最近 scheduled receipt 的 validation.sections；不修改原回执，不重跑八周期全量核验，不盲猜缺口与12月10日同因。

历史复查在北京时间19:25–21:30日更保护区间主动中止，尚未运行10/11月缓存复查，无新增恢复候选。已将入口改为在加载QMT/市场模块前输出 OPEN_CONFLICT_RECHECK_DEFERRED 及退出75，临界跨入保护时段的部分批次也返回75并保存已完成证据。保留二次时段检查、写入锁、严格门禁，不放宽日更优先级。新增2项边界/延期测试，待实机。调用方必须区分75（主动延期或部分完成）与非零故障，不得把延期当作完成。保护期内仅进行轻量既有JSON回执读取；区间外继续原小批复查。未执行新QMT读取、未写正式库、未变更计划任务。


## 12月11日精确隔离定位与日更分项验收

用户实机回执固定 SHA 63895e2e5848516dd66ea36fe0b01c33eb67bdd4733b26d36ff61fe56ce5e800，隔离唯一 SH605033，原因 ValueError: QMT returned no original OHLCVA 1m: 605033.SH。与12月10日开盘价冲突不是同类；不得直接套用开盘报价例外或推断停牌。12月12日 scheduled receipt 五阶段执行PASS，K线5577/5578 PARTIAL，财务本批138/待审330/未遍历2929（PAUSED_SYMBOL_LIMIT，完整性未认证），除权本批80/仍有批次，板块902202条 PASS，交易状态周末跳过PASS。整体验证PARTIAL，跨源UNVERIFIED。财务与复权轮换属于独立未完工作，不调整限额或清空待审。

提交79560744a2a759d9c86754e208ab95968cb8c5ee 的6项历史复查测试全部通过（0.012s），保护期延期回执明确attempted=0，0候选，0下载。历史复查仍未进行。补充精确物理缺失键验证，防止旧报告与现行文件不符。

新增 recheck_dec11_sh605033.py：仅复查12月11日该股票，使用已验收的原始回执SHA、实际部署门禁SHA、当前五周期正式文件及派生台账绑定；检查五周期精确键均不存在、独立官方DAY与正式DAY一致且有正成交、封存校准及聚合规则。优先读原始不复权QMT缓存；可显式 --download-once，仅空缓存允许一次精确单证券单日1m下载，下载前持久化意图，后续执行不重复下载。非空但校验失败不触发重下，不填缺、不放宽严格OHLCVA；只有真实241分钟完整且严格日线对照通过才生成私有五周期候选（241+48+16+8+4=317条），并保存独立回执及源SHA。若原键已存在或部分存在，停止候选构建并报告实际行数，不宣称完成；缺失或错误证据继续隔离。保留日更保护及生产锁，不写正式行情、不覆盖原日更回执，不自动应用旧SZ300462特例事务。新增6项逻辑测试待本机；真实缓存/单次下载及候选尚未执行。候选通过后须以新证据准备单独受控事务并更新有效缺口回执；之后继续10/11月历史开盘冲突复查。


## 精确缺口入口软件验收（尚未恢复行情）

用户固定提交 ae4815a58eaf6d69a6ff6d84dae5ab83f6206a8c，6项 SH605033 专项测试全部通过（0.037s）。真实 CLI 明确返回 DAILY_UPDATE_PRIORITY_WINDOW，0 次下载、无正式文件写入；由于未进入生产读取阶段，不能判断缓存是否为空、能否恢复或已有候选。保留保护期，不因连续延期放宽准入条件。不需再次 fetch、创建 worktree 或重复已通过的测试；用该已验收 checkout 直接执行保护期外的精确单日恢复及10/11月各20键复查。

保护期内可独立读取既有 work/qmt_extra/financial-cache-progress.json，不调用 QMT、不清理队列。已检查 qmt_extra_financial_cache_import.py 的状态契约：pending 每个证券含 reason/asof/detail/attempts，合法原因仅 NO_CACHE、SOURCE_HISTORY_CONFLICT、CACHE_DECODE_ERROR。按 reason 聚合、查看每类少量明细，区分源历史修订、无缓存和解码问题；待审330是12月12日快照，不当作当前必然计数。现有 mass history conflict guard 不放宽。取得实际分类之前不安排财务重新下载、批量接纳或修改历史版本。仍以 AStockDataTools 正式行情清洗为主线。


## 12月13日财务待审实际分类

用户读取原状态：daily_date=2026-12-13，daily_cursor=301682.SZ，daily_sweep_start=2026-11-19，daily_sweep_reached_end=false，pending_retry_cursor=688259.SH；389个待审，比12月12日330增加59。其中388 SOURCE_HISTORY_CONFLICT（99.74%），1 CACHE_DECODE_ERROR（688259.SH，6次尝试），NO_CACHE为0。已展示的历史冲突样本为Top10Holder四只、Top10FlowHolder一只，removed_or_revised=1；不代表其余383只均属这两表。当前严格 _plan_symbol 按九表顺序在第一冲突停止；_prior_rows 比较所有选中历史版本的多重集合并集，故单个旧版本缺失或修订即可阻止全证券提交。这是源历史冲突保护，不是下载失败。暂不修改该保护、不扩展既有Capital字段例外到股东表、不重复尝试688259。最新行情重查仍在保护时段延期，未获取任何真实候选。

新增 diagnose_financial_pending_fields.py：默认 sample-per-table=0 仅从既有状态JSON统计全部原因及首个报告冲突表、记录源SHA；不导入QMT。可选每股东表至多3只、合计6只精确样本，在保护期外利用现有生产 _worker_batch(mode=cache) 读取，不下载；复用 _prior_rows/_rows 核对全部九表，报告多重集合缺失/新增与唯一互相匹配的一字段差异，歧义不归并，比较预算10000行对。不把字段相似视为语义等价，不批准历史修订，不写正式快照或待审状态；使用正式锁及私有临时目录，重查状态未变。新增6项逻辑测试，未在Windows运行；实际字段差异仍未知。后续以表分布和真实字段证据选择修复，保持原始历史快照。先完成最新行情与历史分钟复查再执行缓存样本；保护期内只执行状态分类。


## 12月13日待审表分布实机验收

固定提交 cede7d0e90f723e4eda1b057e45ec6c832dc45ee，6项财务诊断测试全部通过（0.018s）；待审状态SHA 03e28b6c3de1aebaff5b128a077c45e6f826443c4a9950dcc75dc56d7b08c4d5，389只待审（388历史冲突、1解码）。首个冲突表 Capital 185、Top10Holder 151、Top10FlowHolder 46、HolderNum 6，合计388。此前样本选取只覆盖股东两表，不能覆盖最大的Capital组。新版本包含这四表，按既有待审详情抽取Capital的scoped_m_quarter_proof分类（没有则标记未记录），优先不同原因采样；每表最多3只，合计最多12只。当前缓存复查复用全历史Capital语义证明，同时区分仅最新快照差异与全历史并集差异；不推断旧报错仍然适用，不改变生产准入、历史版本或待审游标。新增2项逻辑测试待本机。21:16仍在19:25–21:30日更保护期，最新缺口和历史复查继续延期，0下载、无正式文件修改。下一轮只在保护区间外进行实际读取，独立运行行情和财务检查，不让某一独立检查的非零退出阻塞其他检查；不得绕过保护或重复此前已通过的回归。当前真实缓存字段差异未获得，不能认定任何待审已经解决。


## 真实缓存恢复首批40个股票日（2026-12-13）

固定提交 185950c4125610c2f5655901f5cf5897cd1124ba，8项财务诊断测试通过（0.013s），12只真实缓存样本全部完成，0财务下载。SH605033 2026-12-11 精确物理五周期均0行，执行唯一单日1m下载仍无原始数据，STILL_UNRESOLVED，意图已持久化，回执SHA d96899202ca65b85f8190250b11e63ffe0782c52d553d8035579f7c81d138377。禁止重复下载、不得补造，当前不能宣称修复。

历史报告SHA f98116e6c667b0c553a19df0c7f0cfb1c51af71334ddb9cd7e8b7f0e56d23493 实机确认残余3063。10月135开盘冲突中的首20键全部通过，私有候选SHA 511f18d54c3f84457aed240c31aefb33eacb928719781fe4890849dba20a7c82，源1min f6c2a900ac9938645dc4669f663f1f0427b2bcb55822023678e689f35b117348。11月143开盘冲突中的首20键全部通过，私有候选SHA c07c4bcc2e87af643dda90f7c76f3745c927421a42787f4c50e26a7d7ba0efd6，源1min d4a044794dd2fb2c19a8429da940b6d34bbe6866caa5c0ad59ae4fcb531c0655。两批40/40均真实北交所股票日，原始9:30零成交开盘报价差异通过已部署窄门禁，保留原始价格/量额/时间戳，不调用下载。已恢复私有分钟9640条，五周期预计12680条，尚未入正式库；余238个同类键未复查，不能外推100%最终恢复率。

本轮提高单月缓存键上限至150（默认仍20），下一轮10/11月各一次即可覆盖115/123个未尝试键，原40键按同一源绑定回执跳过。新增 prepare_open_conflict_five_period_patch.py：只消费当前报告/门禁/day/1min SHA绑定的窄例外回执，验证每个键原始分类、advisory、候选SHA、241根实际键与时间格、严格旧门禁必须复现open冲突、新窄门禁重新通过；要求该月全部已知开盘冲突均已复查，失败保持隔离。检查正式五周期无同键冲突、现有派生台账和已封存规则；按原规则派生48/16/8/4根，生成各月独立私有补丁及SHA。11月可复用既有流式事务暂存（新窄历史类型，仅11月最多143键，独立重复严格及窄门禁），备份原五周期/台账，生成journal，不执行替换。10月已存在特例固定生产门禁和第一次4163键附加证明，不能套用旧一次性授权；待新补丁SHA后设计保留原旧例外的第二段精确证明。新类型 apply 明确阻断，待审查重基线逻辑及生产门禁再提交；旧规则不变。尚需处理旧探测回执对后来通过窄门禁键的UNRESOLVED分类（不能当作普通VERIFIED_PRIVATE_241），防止提交后的其他键分类退化。新增8项补丁逻辑测试及既有选择上限回归修改待Windows，未实际生成新补丁或事务，未写正式文件。

## 财务12样本实际字段证据

389待审原账本不变，Capital首冲突185中旧proof分类：176 REPORT_KEYS_ADDED_OR_REMOVED、7 BUSINESS_OR_DATE_FIELD_CHANGED、2 HISTORICAL_BUSINESS_FIELD_REVISION。002188.SZ 实测旧108报告日期、当前109、old_missing=0 new=1；旧proof要求日期集合完全相等，提前拒绝，尚未证明既有报告经济字段一致。后续应另行允许新增键的严格证据路径：旧键必须全部保留且逐键经济字段不变，新增键与旧键分开验证，不能简单忽略日期变化。002850.SZ确有业务/日期字段冲突；200055.SZ全历史业务修订仍冲突，不能因为两个m_quarter相似匹配而放行。12样本中7只另有Capital M_QUARTER_ONLY_CANDIDATE；股东两表的6只定向样本均发现type字段变化（另002850也有type变化），涉及公司、机构投资账户、社保账户、公募/私募基金等分类，不是可忽略无业务字段。HolderNum 002297.SZ declareDate从20261029变20261015，另002328/002572未得到唯一单字段配对；发布时间影响PIT，不能将其忽略。后续以原始快照不可变、观测时点和字段修订版本并存为设计方向；先完成本轮可直接恢复的行情入库，不重复12样本，不扩展生产财务豁免或清空待审。


## 278个历史开盘冲突全数恢复、11月事务暂存验收

用户实机固定提交 65b46e2c3eb7e232cecdd93cd3be66ccb9f35ced，6+8+8=22项回归全部通过。两个队列均已全部复查，无剩余待尝试；10月135/135、11月143/143均通过窄开盘规则和五周期补丁独立校验，无未解决或现有五周期冲突。本轮零下载。10月私有补丁 exact-five-period-patch-20261213-223510-523288 SHA 38e5183c9bae028a20677195d4db328c22e1d4b33e4b1f51f9cc1570c211fa36，新增32535/6480/2160/1080/540=42795行；11月私有补丁 exact-five-period-patch-20261213-223551-145513 SHA bcbf207e831446f6f916e362ff052bc8ad8186981b6ec2832e3b4616e71ff924，新增34463/6864/2288/1144/572=45331行。总计66998条1min原始记录、88126条五周期记录。均未写正式文件。

11月已暂存 exact-append-transaction-20261213-223607-329255，journal SHA aaf201db5754a9cdd539206cac5f066ba346f2daceab68fc8533af3c933f8722；原1min d4a044794dd2fb2c19a8429da940b6d34bbe6866caa5c0ad59ae4fcb531c0655，暂存新424e1cfbe4a799b1db2ecc9f2050f6084f7d30068cd80be2a43e7d382f6c5183；day eb8bbcf7d465831ea363ce91be8385c4c7c1d6d54c7f883d2beea4bfa84a0545保持不变。原1min 27561242行，暂存27595705行，五周期、原台账及事务回执的SHA备份已准备。状态 PREPARED_NOT_APPLIED，不视为已入库。

本轮提交精确11月授权：同时锁定已收到的journal/patch/目录/月/旧新源摘要/日线摘要/143个键数；实际应用仍要求原始分类键集合完全一致，所有暂存/备份/正式文件 SHA 可核对，逐键核对暂存五周期与补丁原值，重新验证窄开盘和严格日线量价校验，任务必须停止且禁用、外部读取者应关闭。依旧是按文件原子替换、可恢复事务，不是跨文件原子写；失败时不自动恢复计划任务。完成后必须物理验证并更新精确缺口报告，保留原始报错、明确FIRST_TRADED_MINUTE_WITHIN_OFFICIAL_DAY_ENVELOPE语义；旧探测回执中仅该精确已提交开盘冲突键可以移除，其他缺口分类继续保留。新增4项回归，待Windows。未执行任何正式替换。

10月与11月共享正式台账，禁止以同一旧台账同时准备两次替换。已实现11月提交且rebase完成后，消费固定10月补丁SHA，复核原始报告备份及当前10月未变源、精确键、严格与窄门禁，再流式暂存10月135键第二次追加。保留原第一次4163键追加证明和全部5个240根原值；预计原94138个241股票日增至94273、1min 22688458增至22720993。新证明字段 october_narrow_open_append 独立；现生产守卫不认第二次追加，apply绑定仍拒绝新10月事务，待其实际新SHA再扩展生产守卫。暂存不部署任何代码到生产目录、不改正式文件、不得放宽原合同。

下一次按顺序：回归、11月精确提交（保护期外、停外部读者、临时禁用单任务）、rebase（预计剩余2920）、恢复任务、10月私有事务暂存。若提交/重基线失败，保留任务禁用，原备份和同一journal用于续跑，不重新生成不同事务。两月最终都完成后预计原3063历史分钟缺口剩2785（极值90、日期不可用2641、网格不完整54）；此前未恢复的SH605033属于另一个12月问题，不计入该数。尚未解决财务版本冲突；不重复下载或扫描已完成队列。


## 11月正式提交完成，10月第二次追加暂存验收

实机提交 189d07d40d488bbec71e1f34336d21a2dd3f2e59，8+3+7+9+7=34项回归全通过。11月143键正式五周期追加45,331行、原日线未变、0下载，所有11个目标文件/台账已交换，EXACT_FIVE_PERIOD_APPEND_COMMITTED；缺口报告rebase通过，当前剩余2920键/455任务，报告SHA b2fc886ef23fcaeaba84019ddbf5cfd850d399e59bb4a0c87afa032de86258eb，11月1min SHA 424e1cfbe4a799b1db2ecc9f2050f6084f7d30068cd80be2a43e7d382f6c5183。计划任务已恢复Ready。10月135键事务成功暂存，journal SHA e310fd13682c476cf8ff76881c0635e49ae195ae6db2c63f1fdc4ae8f75cbd7a，目录 exact-append-transaction-20261213-233404-892330；原1min f6c2a900ac9938645dc4669f663f1f0427b2bcb55822023678e689f35b117348，暂存新 c3dfae43bef18052a496ef121cd5bdc8c4b1917266f86e63f1d81b691b61cb94；日线 a588b0bae2db4c033cbf8c3e91b2dc77e198a47373aa1e72f3acc9189fb9184e。新增42,795行，原94138个241股票日增至94273，保留5个240股票日1200行原值，1min 22688458→22720993。状态PREPARED_NOT_APPLIED，不计入正式恢复数量。

本轮已扩展 market_month_storage.accepted_historical_contract：只接纳上述第二次精确SHA、135键、独立第二证明，仍严格保留首4163键证明、原混合合同和五个例外；不是通用放宽。旧生产文件Git blob 038bb38e1b585bb043e5f10d3707732d71a6f588，新文件 5f85bf93640b14e8a0e9d098a188b7d14ca7128f。正式应用要求任务禁用、外部读者关闭、生产新守卫与试验文件字节一致。10月精确事务绑定和rebase识别第二证明、复核11月已提交报告SHA及原报告备份，旧探测中只有该窄开盘已提交键可移除，原其余冲突证据保留；提交前再次核对5个240例外的原值和暂存值。新增3项合同与重基线测试，尚未实机执行。下一次先运行回归、仅替换已核对的生产守卫文件（保留旧文件备份，不覆盖其他生产代码），再使用固定10月journal正式提交、rebase、恢复任务，运行现有只读行情的closeout更新私有剩余缺口分类。正式文件逐项原子替换并可续跑，不是跨文件原子事务；失败保持调度禁用以便续跑。若旧生产守卫或台账已发生外部变化，停止而非强行覆盖。预计最终剩2785键（90极值、54不完整、2641日期不可用），须以实际closeout输出为准。此轮未访问Windows文件、未执行正式替换、未重新下载。


## 2026-12-14 October deployment and apply interruption

Windows f9237dcf32a8c6597516f18343cdab618f50c4f0: 20/20 relevant tests passed; first deployment stopped before disabling task due to raw Git blob mismatch. Windows efb02c198526b595d63d435602e163f7d99f8b1f: 5/5 deployment tests passed; production old storage guard raw blob 76e210d8915525897c2e4ca88e4deba9e7435b8a, 650 CRLF, normalized blob exactly 038bb38e1b585bb043e5f10d3707732d71a6f588. Exact original bytes backed up; production storage guard deployed at blob 5f85bf93640b14e8a0e9d098a188b7d14ca7128f. Subsequent apply stopped at NARROW_HISTORY_PRODUCTION_GATE_CHANGED, before swap; scheduler remains disabled per log. No new formal market writes reported. Likely cause is the LF-only detached checkout introduced to preserve exact storage guard bytes, but update_market.py production/raw checkout hashes were not printed; do not claim confirmed until new evidence. Apply now retains exact deployed update_market.py raw SHA d1f57a8b99ba2ae2fecd80c8be0b01bf7bbc50ee4df68ca301e653d1c104efaf and compares normalized LF bytes of the loaded module against that exact deployed file. No normalization of production pin, journal, patch, ledger, market files or storage guard. Emits both actual SHA values and equality. Two additional tests pending Windows. New recovery-only --check-unapplied requires the pinned October journal, all 11 formal targets still OLD, unchanged day and post-November report, no pending daily intent, same production storage guard bytes, pinned production gate and old accepted ledger/derived source contract. Only success permits caller to re-enable daily task on fully unapplied state; partial swap or any source drift keeps task disabled for recovery. Same existing transaction, no new downloads, no new staging or re-deployment. If priority window reached, run recovery-only path and restore daily task when safe. No actual Windows execution in this turn.


## 2026-12-14 priority deferral and shared-ledger-only refresh

Windows 06305005b38dfbf48fa2b43eb3a78933c9831f01: 9/9 apply tests passed. Actual deployed update_market.py SHA d1f57a8b99ba2ae2fecd80c8be0b01bf7bbc50ee4df68ca301e653d1c104efaf matches original pin; loaded LF checkout SHA ea6f266a3195c1db47cceec84f8c297e27c1bea04347fafc4d4b3614a23ed819, LF bytes identical. Confirms the second mismatch was exclusively line endings. At 19:28 China time apply was deferred; OCTOBER_SAFE_TO_RESUME verified all 11 targets OLD, production accepts old contract, no formal writes; SCHEDULER_SAFELY_RESTORED confirms task enable succeeded. No new repair rows committed; historical remainder 2920, October135 pending. Do not disable scheduled task during protection or repeat accepted tests.

Tonight's normal daily update may advance shared minute/derived ledger hashes; original October journal cannot overwrite those newer entries. New refresh_october_narrow_transaction.py verifies the original exact journal/patch, day/report, gate, all nine month-specific target/staged/backup hashes, original old and staged shared ledger hashes, and requires current October entries exactly match original old entries. It constructs only the October ledger delta, preserving every other current ledger entry and rejecting any unrelated original staged delta. If both shared ledgers unchanged returns 0 and original journal can be used. If drift is confined outside October entries, generates a NEW private journal with current shared ledger backups and merged staged ledgers, reuses only verified private market/transaction files and private backups via hard links; never links formal files, never reconstructs Parquet. Original journal and files remain immutable; new journal returns 76 and must be explicitly pinned before apply/rebase, not automatically accepted. Protection deferral returns75. Five added tests pending Windows. No actual shared-ledger drift or refreshed journal observed yet, no new formal writes. After daily window, execute refresh; apply original only if it remains valid, otherwise return new journal evidence for exact pin. If any target/source changed beyond scope, stop. Keep scheduler enabled until an actual commit attempt outside protection.


## 2026-12-14 exact refreshed October journal pin

Owner Windows at 08c5dada: all five shared-ledger refresh tests passed. The normal daily update changed both shared ledgers, so the original staged October transaction must NOT be applied over them. Refresh succeeded at 21:39 China time: journal a5a1afa39357c291bd19195612f13e12e0251908cb0c961de3d5cb4b50381ecd, parent e310fd13682c476cf8ff76881c0635e49ae195ae6db2c63f1fdc4ae8f75cbd7a, transaction exact-append-transaction-20261214-213941-923175, same 135 keys and new October 1min c3dfae43bef18052a496ef121cd5bdc8c4b1917266f86e63f1d81b691b61cb94. Only private ledger backups and staged ledgers refreshed; no formal writes, no Parquet reconstruction, no QMT downloads. Both refreshed ledger pre/post SHA pairs are explicitly pinned in code. Accept only the exact journal/folder pair and existing patch, day and minute SHA bindings; retain the original pin for historical verification and refresh input, never accept an arbitrary new journal. Application still checks all 11 target/backup/staged hashes, original classification, production guard, narrow OHLC and legacy 240 values; the recovery-only path also recognizes the exact refreshed journal. Fresh narrow swaps refuse the daily priority window. The existing rebase path recognizes the refreshed proof and preserves unresolved keys. Added two focused tests and switched October rebase regression to refreshed proof; Windows execution pending. No production module change or second refresh is required unless current evidence drifts. Next: outside protection, stop external readers, run focused tests, disable the single Ready task, apply the refreshed journal, rebase and verify the residual report (expected 2785, not yet measured), then restore scheduler. On failure, restore only if the pinned all-OLD recovery check passes; otherwise keep disabled and resume the same journal. No additional downloads or historical audits.


## 2026-12-14 October committed; remaining exact minute review

Owner Windows 46dce32: Python project venv 3.11.9, 11+3 tests passed (earlier system Python 3.15 missing NumPy was an invocation error, not transaction failure). All 11 targets swapped; 135 October keys added 42,795 rows across five periods, DAY unchanged, zero downloads. Rebase PASS, report SHA af667c5f4fffff0203462054a8549389e44920a3f3ef8b7c622973a18ab38649, October 1min c3dfae43bef18052a496ef121cd5bdc8c4b1917266f86e63f1d81b691b61cb94, November unchanged 424e1cfbe4a799b1db2ecc9f2050f6084f7d30068cd80be2a43e7d382f6c5183. Scheduler restored. Closeout confirms October extrema55/date unavailable182/grid41; November extrema35/date unavailable2459/grid13; total 2785 keys/383 jobs, eligible jobs both zero. Combined narrow-opening repair 278 keys/88126 rows now committed. No more opening-conflict transactions or repeated broad downloads.

New recheck_exact_residual_minutes.py binds the actual post-October report, exact month classification counts, formal day and 1min hashes, deployed gate and sealed calibration. Reviews only 96 October and 48 November keys, excludes 2641 date-unavailable keys. Reads existing QMT 1m without fill or history download; distinguishes empty, missing 09:30, other missing, duplicate/off-grid/wrong-date/subminute/parse failure. For full 241 grids, replays strict gate; only exact extrema failure may exercise the existing permissive rule, and requires ZERO_TURNOVER_QUOTE_ONLY advisory and no traded-only DAY differences. Strict candidates and quote-only diagnostic candidates are separate statuses, private only, no authorized append; no price or timestamp changes. Records source hashes and exact private candidates, retains resumable receipts, respects daily protection and canonical writer lock. Before any formal admission, independently verify all five period aggregation and consumer envelope implications; quote-only candidate does not imply a safe backtest price. Six new synthetic tests pending owner Windows. No real 144-key reads performed by this commit, no change to production code, no formal writes. Keep scheduler enabled. All owner commands must use project .venv absolute Python path.


## 2026-12-14 residual cache review completed; strict private patch preparation

Owner Windows 136e0ef: six tests PASS; 144/144 reviewed, zero QMT history downloads, no formal writes. October 35 strict / 56 quote-only / four incomplete / one open conflict; November 13 strict / 35 quote-only. Both private candidate files sealed. 48 strict candidates (15,216 five-cycle rows if approved); 91 quote-only candidates remain quarantined; four incomplete and one opening conflict remain unresolved. Do not count any as committed. New script prepare_residual_strict_five_period_patch.py pins both observed receipts and candidate hashes, revalidates every candidate and exact prior class, strict rows only enter private five-period output, checks derived physical OHLC invariance, sealed rules and formal collisions. Separately measures quote-envelope violations and affected positive-turnover higher-period buckets; no quote-only row is added. Output has a distinct non-transaction format and append_authorized=false. Existing October ledger admits only the two pinned appends; a third append needs explicit new transaction staging and owner SHA evidence, not reuse of the old production guard. Five synthetic tests pending Windows; no real private patch generated here, no formal write, no main or scheduler change.


## 2026-12-14 strict private patches accepted for stage-only preparation

Owner 6bb230f: 5/5 tests passed. October 35 strict keys / 11095 rows, patch residual-strict-five-period-20261214-230120-210710 SHA f11171be8c9442ebacf16043b7ccb90f953060ad7dfe2e633bef112c52ce56df. November 13 / 4121 rows, patch residual-strict-five-period-20261214-230203-424148 SHA 044371634f38c433bae8f0b5941527a93802f6f160e895eeaed4609f06124772. Actual quote impact: 106 outside-envelope 1m bars, none positive-turnover; each higher period has 91 outside-envelope positive-turnover bars affecting all 91 days. Keep all quote-only keys excluded; no synthetic price edits. October first, because both months share ledger targets. Explicit --residual-october-stage admits only observed exact private receipt, post-second-append baseline, strict QMT_INCOMPLETE_GRID prior keys, original sealed review candidate equality, strict OHLC and four-cycle reproduction, 5 legacy 240 keys preserved. Third proof staged privately, expected 94308 native stockdays and 22729428 total 1m rows. Existing apply refuses private folder/format and production guard remains unchanged. Journal append_authorized=false; new observed staged SHA and separate explicit production/apply/rebase pins required before any replacement. Stage only one month; November staging after October closeout to avoid stale shared-ledger snapshots. Five new tests and historical transaction regression pending Windows, no formal writes or scheduler changes here. No QMT download.


## 2026-12-14 October third strict staged journal pinned

Owner b18e614: 5+9 tests PASS. Journal 618184fa6cdb4cb3b34f3589579c9c28a65fe8d2aa6d7b428c844e4846c91a76, folder exact-append-transaction-20261214-230720-826162. 35 keys/11095 rows; new 1min SHA 6fe924bac6365c1578d851f0c860ab9a90e5e626b1caaa8438dd1a0a50dfae9d, 94308 native stockdays/22729428 total, five legacy 240 preserved. Owner actual sorted key-list SHA f596a8b4df8607c0592bce8fe403edb3404c0c621d22075c49e9c3604a716a9f. Exact journal and patch pinned in apply and rebase, no widening of strict OHLC or quote-only admission. Production storage guard accepts original/first/second and third exact state only; old source backed up before scoped deployment. Scheduler must be disabled and readers closed for apply. Recovery allows scheduler restoration only on all OLD targets and acceptable old contract, otherwise resume exact journal. Rebase credits only exact prior incomplete-grid evidence for these 35 keys. New tests pending Windows; no formal market files, production guard or scheduler changed remotely. November 13 keys staged separately after October committed/rebased, so shared ledgers are current.


## 2026-12-14 October third append committed; November strict residual stage

Owner 1790efe6: tests 7+3+11 PASS (3 historical tests executed twice), production guard deployed SHA 4dffc4a2e8df70460836332bfb636b0fa0ef67a7da0f7e2b1b264fdb0e83904c. All 11 targets swapped, 35 strict keys / 11095 rows committed, DAY unchanged, zero downloads, rebase PASS report c6c312e91eca452d224abf8a0dc21863c1ac68647c0fb6fe830b781d81ce61ed; scheduler restored. Closeout 2750 keys / 373 jobs, October extrema55/date unavailable182/grid6, November extrema35/date unavailable2459/grid13, eligible both zero. No rerun of October. Added explicit --residual-november-stage, pins already generated November private patch 044371634f38c433bae8f0b5941527a93802f6f160e895eeaed4609f06124772 and current report, original report backup, committed October proof and physical 1min/DAY, exact 13 prior grid keys, original receipt/candidate and strict source equality, full four-cycle reproduction, new shared-ledger preimages. October storage contract unchanged; no new production module deployment needed for November. Private stage only, append_authorized=false; existing apply does not accept November residual folder until separate observed journal pin. Four new tests pending owner; no QMT read or download, formal writes or scheduler changes. Expected after November commit 2737 remaining keys (2641 unavailable, 90 original extrema, 6 original incomplete; current diagnosis 91 quote, 4 incomplete, 1 opening). No synthetic repair.


## 2026-12-15 November strict residual staged journal pinned

Owner 109293f: 4+5+9 tests PASS. Journal 484cf55cc0ba3407251c3c9823018ea47e5a757db8f7935d35c9fd52fa6b8b36 folder exact-append-transaction-20261215-103711-545823. 13 keys/4121 rows staged, 1min total 27598838 new SHA d2ec3c644f7091762ffc56ccb9e5b45c5177f57acaa892f273083848267f1b2e. Exact sorted key digest 73a28243ad898d8bb5a5c55c7fb5b1b6021097e441f6f4d6bc9fb8c3b7bfd285 calculated from owner residual review log. Current report c6c312e91eca452d224abf8a0dc21863c1ac68647c0fb6fe830b781d81ce61ed. Apply/rebase explicitly pin observed journal, original patch, key digest, strict OHLC, prior incomplete-grid evidence; no quote-only or opening-exception admission. Verify deployed October third guard SHA and preserved non-November ledger entries and physical October files; no production code change required. Read-only preflight before disabling schedule; recovery proof requires all 11 OLD and old contract; otherwise resume exact transaction with readers closed and scheduler disabled. Three new tests pending owner machine; no formal writes, scheduler changes, or downloads executed remotely. Expected final remaining 2737 keys. Stop repeated cache probing; later resolve single opening candidate and hand off remaining unavailable/quote/incomplete categories explicitly.
