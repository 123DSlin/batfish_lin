# 更新与推送记录

本文件从本目录建立时开始维护。以后每次修改完成，以及每次 commit / push，都追加记录：日期、目的、变更文件、验证结果、提交与推送状态。未发生的操作明确标记，不将本地修改描述为已推送。

## 2026-12-15 — 新增 Stage4_plus 优先级子规约脚本并修复 Stage3 快照释放与区间化简

- 目的：
  1. 新增 `4_plus_priority_subspecs.py` 与 `forwarding/priority_subspecs.py`，按无故障情况下的设备路由优先级（最长前缀 → AD → BGP LP/AS-path/originType/MED/router-id/peer IP）对端到端路径及全网各设备（on-path / off-path）的兼容分支排序，输出 on-path 交集子规约与各设备逐优先级子规约。
  2. 修复 `3_branch_simplifier.py` 中 `_target_dependent_route_snapshots` 依赖不完整名称白名单导致布尔策略开关（如 `prepend_aspath_enable`、`match_community_list_enable`）与同行 line 子规约自相矛盾、且可能误释放 peer 边界快照的问题；改为基于 `_device_value_dependencies` 数据流仅释放本设备 `_current_best_*` / `_selected_import_*` 观测，同时在 `_proved_readable_value_interval` 纳入目标原值以经 Z3 等价验证折叠整数区间。
- 变更文件：`3_branch_simplifier.py`、`4_plus_priority_subspecs.py`、`forwarding/priority_subspecs.py`、`tests/test_prefix_line_specialization.py`、`tests/test_priority_subspecs.py`、`RECORD.md`。
- 验证结果：
  - 定向测试集（`test_prefix_line_specialization`、`test_singleton_destination`、`test_consistency_seed_modules`、`test_priority_subspecs`）50/50 全部通过。
  - Q2（`k=2`，`d -> 5.5.5.5/32 -> x`）重跑 Stage 3/4 与优先级脚本：`A.FROM_S__Seq0__Line2__prepend_aspath_enable` 与 line 级一致恢复为 `empty`；`B` 在 `b-s` 上不再误锁死布尔/community 开关，且 `prepend_aspath_cost` 在 `b-s` 为 `(>= ... 0) AND (<= ... 1)`、Stage 4 求交后为 `(= ... 1)`（均通过 Z3 `UNSAT` 等价性校验）。
- 提交与推送状态：仅同步 `tools/auto_traffic_symbolic`，不混入仓库其他未提交修改；本条记录随代码提交，推送结果以远端 `origin/feature/yu-symbolic-route` 为准。

## 2026-12-15 — Stage2 新增符号一致性模式与对比模式

- 目的：保留原 Stage 2 逐故障枚举模式（`enumerate`，默认不变），同时新增纯符号反例查询模式（`symbolic`）与双模式对比模式（`compare`），支持 soundness 一致性校验与耗时对比。
- 变更文件：`consistency/checker.py`、`2_consistency_checker.py`、`tests/test_consistency_seed_modules.py`、`RECORD.md`。
- 实现要点：`symbolic` 模式对常量配置与 `0_FAILED-EDGE_*` 桥接做代入，并精确裁剪无关远端链路，构造单次符号反例查询 `guard(F) ∧ budget_k(F_rel) ∧ ¬(∃state. Body)`；若返回 `sat`，提取反例故障并回原 seed 复核 `UNSAT` 与 `unsat_core`。`compare` 模式同时运行两种方式，若结论分歧立即 fail-closed 报错 `SOUNDNESS_MISMATCH`。
- 验证结果：
  - `tests/test_consistency_seed_modules.py` 全部 28 项测试通过（含全局 `compare`、注入矛盾故障的 `UNSAT`/`unsat_core` 一致性及非法 mode 校验）。
  - Q2（`runs/q2_github_fields_20261214/work`，`k=2`，11 分支）：11/11 `agreed=True`，总耗时 `enumerate` 2.101s vs `symbolic` 1.528s（整体 1.38x，覆盖全故障的 `s` 分支 4.48x）。
  - `symbolic_output_0010`（`k=1`，`/24` 网段，7 分支）：7/7 `agreed=True`，其中 `r1` 因存在 32 位 BitVec `0_dst-ip` 触发 `qe` 较慢（0.071s vs 12.268s），验证了保留双模式的价值。
- 提交与推送状态：仅同步 `tools/auto_traffic_symbolic`，不混入仓库其他未提交修改；本条记录随代码提交，推送结果以远端 `origin/feature/yu-symbolic-route` 为准。

## 2026-12-14 — Stage3 基础兼容性与实现清理

- 提取 `_SmtDocument.fixed_config_values`，让完整分支投影和整行到字段特化复用同一套固定配置代入，删除特化函数未使用的 pins 参数。
- 特化前检查父行包含完整目标，且不残留目标行以外的模型符号；异常或未证明等价仍回退直接符号投影。修正普通字段 provenance 错误指向 IP/mask 专用上游函数的问题。
- prefix 专项测试从8项扩展为15项，新增非单地址 /24 覆盖、全称符号故障、普通布尔字段、父行残余符号、缺失联合目标、UNKNOWN 等价拒绝和 consistency gate 拒绝发布。与单地址、路径、来源、域分类合计46项测试通过。
- 真实Q2兼容性回归覆盖串行API、并行CLI、原报告读取器和Stage4消费者。378项分支契约比较与43项最终契约等价检查通过；输出schema、目标及释放字段保持兼容。产物与可复现脚本在 `runs/stage3_compatibility_20261214`。
- 历史样例不通过原因已定位：三个整行投影触及30秒solver超时，具体目标保存于 historical_fixture_diagnosis.log；没有删除测试或将超时视为通过。
- 只同步 `tools/auto_traffic_symbolic`，不涉及仓库中其他未提交修改；本条记录随代码提交，推送结果以远端现有分支记录为准。

## 2026-12-14 — GitHub 留档及 prefix 字段流程对齐

- 用户要求先上传修改前记录，再修改算法，并明确使用 `123DSlin/batfish_lin` 当前 `feature/yu-symbolic-route` 分支，不新建分支。已先推送快照 `16a9fc83ee`，版本化位置为 `tools/auto_traffic_symbolic`；独立开发目录仍为本目录。其他已有未提交修改未混入快照。
- Stage3 改为先求整行，再按 SpecLens 的 line-to-field 方法固定其他配置，保持 IP/mask 联合释放。新增 `symbolic-line-specialization` 来源记录，保存父行公式、联合目标和固定兄弟字段。
- 每个候选继续与完整 symbolic field projection 做等价检查。字段与整行释放不同路由观察、候选过宽/过窄或化简失败时，回退原直接符号投影。整行失败不抑制独立字段求解。没有照搬 concrete 变量消失后补回原值等式的处理，没有添加 mask/length 绑定或源命令 CIDR 限制。
- 新增8项针对联合范围、错误候选拒绝、回退及错误隔离的测试；连同单地址量词、路径与provenance，共33项定向测试通过。
- 真实Q2重新生成 Stage3/4 和 forwarding 契约：11个branch、137字段投影、52行投影，最终29字段/14行。36个字段采用整行特化，99个域等价，2个保留直接staged投影。修改前后232项branch/最终契约全部等价（其中2项仅文本不同）；14个完整seed的覆盖反例检查和66个规范覆盖前缀见证均通过。
- 独立审查产物：`runs/q2_github_fields_20261214`；原Q2契约保留供比较。本轮没有改动Userstudy或前端。
- 历史 `symbolic_output_0010` 集成测试不作为通过证据；修改前快照和修改后回归均为13项测试、相同2项失败，完整日志均保留。当前Q2和新增定向测试单独验证，不绕过历史检查。
- 本条记录随实现一并提交；实现提交及推送结果以 Git 远端记录为准。

## 2026-11-28 — 建立独立开发副本

- 来源：`../auto-symbolic_netsubspec`；目标：当前目录。
- 复制并逐文件校验 186 个文件，排除 `.git`、Python / mypy 缓存和 `.DS_Store`，保留源码、文档、测试及已有样例输出。
- 尚未修改算法，尚未运行 pipeline。
- commit / push：未执行；当前副本不包含 Git 元数据。

## 2026-11-28 — 记录 forwarding 与到达性设计

- 新增 `docs/FLOW_FORWARDING_DESIGN.md`，明确唯一 branch 模型、跨设备条件兼容、forwarding 结果与期望到达性的区分。
- 新增本记录文件；README 添加文档入口。
- 对照现有 userstudy Q3 / Q4 customer_net2 导出的性质断言，未找到题目原文，不将样例断言推广为全部 Q4 要求。
- 验证：检查文档内容及引用源文件；无运行时代码变更，未运行测试。
- commit / push：未执行。

## 2026-11-28 — 核对 Q3/Q4 forwarding 与故障范围

- 补充设计文档：Q3 的无故障多下一跳转发图、Q4 私网过滤与入口无路由、旧 SMT 故障固定为 0 的限制，以及 final-node Null0 的查询终止语义。
- 依据：旧 userstudy RIB/SMT、网络配置和 SmtReachabilityTest 的性质注释；未重新执行故障案例，不宣称已验证故障切换。
- 验证：源码与导出交叉阅读，无算法变更。
- commit / push：未执行。

## 2026-11-28 — 更正 Q3/Q4 数据来源

- 用户明确指定 Userstudy /userstudy_1/questions/q3、q4 的 forwarding.json；同时读取相邻 scenario.json、traffic.json 以核对性质。
- 前一条记录所用旧 userstudy 案例并非用户所指，撤下设计文档中的对应分析。历史记录保留以解释更正。
- 正确语义：Q3 为 k=1 容量要求；Q4 为 k=2 容量要求且仅 F1 必须到达，F2 允许没有可用路径。
- 验证：解析 JSON，Q3 8 cases；Q4 29 cases，其中四个 F2=[]；未运行转发验证。
- commit / push：未执行。

## 2026-11-29 — 确认可达性语义并完成实现设计

- 以用户纠正为准：Q3 F1/F2 都必须可达；Q4 只有 F1 必须可达。之前从 JSON 缺字段推断 Q3 无到达要求的结论撤销，历史记录保留。
- 修正 FLOW_FORWARDING_DESIGN.md，并新增 GUARDED_FORWARDING_IMPLEMENTATION.md：输入、lookup/stack 状态、故障条件组合、branch/contract 精确关联、来源校验及实施验收。
- 源码核实：顶层副本缺少新版本的 NO_ROUTE 支持；Stage 3 已有 guard/seed/contract 来源；Java 转发层尚缺面向 Python 的 branch provenance 导出。
- 本轮完成设计，未增加 CLI 或算法代码；M1–M4 尚未实施，未运行 pipeline/测试。
- 验证：核对具体类/字段和文档链接；未将展示 JSON 当作已验证转发结果。
- commit / push：未执行。

## 2026-11-29 — 按用户收窄范围，新增路径/branch/契约关联基础实现

- 撤销前一版设计中 NO_ROUTE 前置条件、所有合法故障逐项记录和完整可达性验证要求。forwarding.json 仅为思路参考。
- 新增 forwarding/paths.py、forwarding/__init__.py 和 6_guarded_forwarding.py。复用已有 RIB 与 Stage 3 分支契约，按共同故障 guard 展开路径，逐设备保留 branch 和 fields/lines，不求 intersection。
- 新增 tests/test_guarded_branch_paths.py；实际 Z3 下 7 个测试通过。测试涵盖共同 F 剪枝、精确契约关联、来源过期/缺失、预算错配及明确的能力边界。
- 历史 symbolic_output_0010 集成尝试检测到 stale seed（r1），退出；未修改历史结果。尚未得到新鲜产物端到端验证。
- 当前仅直连 eBGP/明确接口的 IP；SR、递归转发未实现，不宣称完整 Q3/Q4 已支持。设计文档重写为当前实际范围和待完成事项。
- commit / push：未执行。

## 2026-11-30 — 分别重新生成 Q3/Q4（执行中）

- 新增 tools/run_userstudy_exports.py：独立复制输入、规范化 required flows、按题目设置 k 和 ingress，保留命令、输入哈希、日志及导出清单。Q3 required=F1/F2、k=1；Q4 required=F1、k=2。未修改 Userstudy 原始文件。
- 首次沙箱调用因 Bazel /var/tmp 缓存不可写退出；已使用授权后的执行方式重试，正在构建。
- 检查发现 TrafficSmtEncoder 固定严格 <，与两题 <= 不符；增加解析/传递 capacity operator，默认仍为 <，新增 <= 边界测试。最终产物需核对实际比较符。
- 待运行结束后追加结果；当前不宣称导出或路径关联已成功。
- commit / push：未执行。

## 2026-11-30 — Q3/Q4 独立 SMT 导出完成，记录真实集成结果

- 成功运行两次 Batfish testReachability，每题产生 30 个真实导出文件。目录：runs/userstudy_20261130_190206/{q3,q4}/exports/smt_output_0001。输入副本、日志、manifest、SHA-256 与 export_validation.json 已保留。
- 已核对：Q3 k=1、reachable_s/reachable_x；Q4 k=2、reachable_x；两题各 14 个有向容量断言，比较符均 <=。reachabilityFlows 元数据与测试 PASSED 不等同于完整 SR 可达性证明。
- 修复 TrafficGraph/TrafficSmtEncoder 读取并保留 < 或 <=；4 个 Java 导出器测试通过（本机 JDK25/11 与旧 Bazel runner 不兼容，改用已安装 JDK23 后通过）。
- branch_loader 从真实 0_traffic.json 补充 IS-IS-only 物理邻接，避免 eBGP 邻接表漏掉 a-s 等边；相关 Python 测试 8 项通过。
- 两题都尝试 Stage 1：Q3 在 228 个未处理 IS-IS assertions 停止；Q4 在 ISIS_L2 IMPORT record / predecessor MAIN route 适配处停止。未忽略断言、未删 IS-IS、未生成伪造子规约。当前导出完成，路径/branch 子规约端到端尚未跑通。
- commit / push：未执行。

## 2026-11-30 — BGP-only 重导出与 branch/path 集成

- 按用户要求将 export runner 改为 SMT_PROTOCOLS=BGP。固定本机 JDK23 和 Parboiled 所需 java.lang opens 参数。两次启动失败目录 191616/191651 保留，最终有效目录 runs/userstudy_20261130_191724。
- Q3/Q4 分别生成真实 SMT output，k=1/2、入口 x|s/x，输入副本和哈希独立保存。
- 修正上轮新增物理邻接对 BGP scope 的影响：保留原始 bgp_topology，checker 用原 eBGP 会话识别 BGP 设备，实际路径仍可读取物理拓扑。s 不伪装为 BGP 设备，其 SR 能力缺口单独报告。
- 修正 Stage 3 的 host destination 与 /32 请求等价关联，增加回归测试。相关 Python 测试 9 项通过。
- Stage 1–3：Q3 7 个 BGP branches、Q4 10 个 BGP branches，均 PASS。不运行 Stage 4 intersection。
- F1 路径关联：Q3 X→D、X→A→D；Q4 另有 X→B→D。每条包含沿途 branch、guard、真实 seed hash、字段/行契约，关联完整。
- 范围限制：BGP-only 的 SR policy 导出为空。Q3 必须可达的 F2 尚无可用 SR/IS-IS branch 契约，不得报告整题 Q3 完成。Q4 也未计算 F2 负载。traffic SMT 在缺 SR 控制面时不能作为完整两 flow 流量证明。
- commit / push：未执行。

## 2026-11-30 — 纯 BGP demo_config：X 单起源前缀到 D

- 用户要求先运行无 IS-IS/SR 的 demo_config，并将 S 改发其他前缀以免干扰。修改 batfish/networks/demo_config/S.cfg：TARGET 与 Loopback0 的 5.5.5.5 均改为 6.6.6.6；X 保持 5.5.5.5/32。
- 新增 tools/run_demo_config.py，独立复制输入、保留命令/哈希/日志，BGP-only、k≤1，检查 D→X 的目标前缀可达性。此前双起源运行 193346 不用于结论；有效运行 runs/demo_config_20261130_193424。
- 真实导出与 Stage 1–3、路径关联全部成功；9 个 branch 子规约；D→X、D→A→X 两条 guarded 路径均附沿途 branch 与字段/行子规约。未做 intersection。
- D 无故障实际 RIB 学到 5.5.5.5/32，下一跳 X / 10.1.1.2。Z3 不可达反例为 UNSAT；去掉性质并固定无故障的基础编码 SAT，排除空模型。
- 本次解释为前缀从 X 通告到 D，数据 forwarding 方向 D→X；未声称目的属于 X 的数据包应从 X 发到 D。
- commit / push：未执行。

## 2026-11-30 — k≤1 / k≤2 完整双层报告（运行中）

- 按用户要求分别重新导出 k=1/2，增加 Stage 4 原始 intersection，并生成逐路径/设备/branch/字段和行契约的完整 Markdown 报告。S 保持 6.6.6.6/32。
- 新增 run_demo_comparison.py、render_demo_reports.py；run_demo_config.py 支持 --k、--timeout；path JSON 额外保留 branch_name。
- k=1 Stage 1–4 与 paths 均成功：9 branches，Stage 4 为 38 fields/16 lines，2 条路径。
- k=2 初次 Stage 3 三个目标在默认 30s 下超时；已归档失败日志/产物，使用 180s 单查询时限重试。未将 FAIL 结果用于 intersection 或最终报告。
- 9 项路径关联回归测试通过；最终结果待后续条目补充。
- commit / push：未执行。

## 2026-11-30 — k≤1 / k≤2 子规约及路径展开最终交付

- 对照目录 runs/demo_comparison_20261130_194546；两题使用完全相同的配置哈希，分别独立导出 k=1/2。
- k≤1：9 个 branch；Stage 4 38 fields/16 lines；路径 D→X、D→A→X。
- k≤2：10 个 branch；Stage 4 38 fields/16 lines；另有 D→B→X。Stage 1–4 与 path association 均成功。
- 为解决 k2 超时，精确消去单地址目标域的目的量词，以及有显式 0/1 边界和 Boolean 桥接等式的冗余整数链路别名；故障仍符号化、未枚举故障、未改变预算。3 个专项等价性/边界测试通过。旧 180s 原式及 host-only 尝试被新结果取代并终止，其日志保留；最终 aliases 优化版在 60s 时限下 PASS。
- k1_subspecs.md / k2_subspecs.md 各包含全部逐设备 intersection，以及逐路径、逐设备 branch guard、candidate ID、seed hash 和完整 fields/lines 子规约；不在路径部分额外求交。配置 owner 与验证设备分别标注。
- 验证报告覆盖所有路径设备、branch 与契约；Stage 4 源哈希、路径报告源哈希均与实际 Stage 3 字节一致。
- commit / push：未执行。

- 补充核对 k1/k2 的最终交集差异：D 的 FROM_B prepend cost 从非负收紧到 [0,1]，enable 从 unrestricted 收紧为 true，相应行契约收紧。另两条前缀列表行仅公式形式不同，SMT 等价检查为 UNSAT；比较原公式保存在 intersection_changes.json。

## 2026-11-30 — 路径结果改为原生子规约文件布局

- 根据用户澄清，逐路径呈现不是 Markdown 汇总报告：新增 forwarding/output.py，按每条路径生成 path_XXX_<devices>.txt/.json 以及配套同名目录。
- 每个路径目录内按位置/设备分目录（如 01_d、02_a、03_x），保存 branch.txt、完整 branch.json、field_level_subspecs.txt、line_level_subspecs.txt。位置编号防止设备重复经过时覆盖 branch。
- 使用原 save_field_level_subspecs/save_line_level_subspecs，保留 Config Variable/Line Group/Subspecs 版式和 empty 语义，不求新的 intersection，不合并其他分支。
- 6_guarded_forwarding.py 已自动调用该输出器；原 Stage 4 按设备的结果不变。对现有 k1/k2 结果已生成各自的 D_to_X_paths/ 目录，共 5 条路径、13 处设备-branch 关联。
- 新增重复设备及原格式读回测试，PASS；实际产物逐一验证 branch JSON 完整相等、字段/行契约原格式读回一致（原 line loader 将 empty 读为空列表），全部通过。
- 文件入口：runs/demo_comparison_20261130_194546/path_files.json，以及每组 6_guarded_forwarding/D_to_X_paths/index.txt。
- commit / push：未执行。

## 2026-11-30 — stage1 → stage2 → stage3 → stage4 → stage4_plus 全流程规范化

- 按用户指定，将 run_demo_config.py 流程固定为五阶段：Stage 1 slice、Stage 2 consistency/seed、Stage 3 branch 子规约、Stage 4 按设备 intersection、Stage 4_plus 按路径组织原始 branch 契约。
- 每个新运行根目录直接包含实际 stage1/stage2/stage3/stage4/stage4_plus 目录；旧工作目录名通过符号链接兼容现有组件。修正路径关联的 seed 安全检查，以解析后的真实 stage2 根为边界。
- 新增 4_plus_path_subspecs.py；每路径一个文件夹，内含 path.txt/path.json；各位置/设备子目录含 branch.txt/branch.json、实际 seed.smt2、field_level_subspecs.txt、line_level_subspecs.txt。复制 seed 前重新核对源哈希，拒绝过期 seed。
- 从新 SMT 起完整重跑：k1=runs/demo_config_k1_20261130_201238，k2=runs/demo_config_k2_20261130_201306。两题 generation 及五阶段均成功；branch 数 9/10，路径数 2/3。Stage4 两题均 38 fields/16 lines。
- 两组共 13 个 seed 副本逐字节等于 Stage2 原文件，SHA-256 与 branch 契约一致；全部字段/行文件经原 loader 读回核对通过。增加实际 seed 复制与过期拒绝测试；2 个输出器测试、9 个路径关联测试通过。
- 总入口 runs/demo_comparison_20261130_201238/README.md；验证清单 stage_layout_validation.json。
- commit / push：未执行。

## 2026-11-30 — Stage4_plus 每条路径覆盖所有设备

- 根据用户纠正，每条 path 下不再仅包含沿途设备，而是包含 Stage3 scope 的全网设备 A/B/D/S/X。Stage1–4 不改动，不重复求解。
- 新增 BranchPaths.attach_network_branches：对每个 path guard，为所有设备选择与之共同 SAT 的已有 branch；保留 path_context_guard_smt。不同分支可能互斥，不宣称它们同时成立，不做新的 intersection，也未把原分支契约冒充路径条件下重求的契约。
- Stage4_plus 目录改为 path_XXX/devicename/branch_name_id/：每 branch 保留 branch.txt/json、实际 seed.smt2、字段/行子规约。每设备有 device_context.json，记录是否在路径上以及未被既有 branch 覆盖的条件。
- k1/k2 已重新生成 stage4_plus；旧仅沿途设备版本保存在 stage4_plus_path_only_archive。5 条路径每条均有全部5设备，共35个兼容 branch 引用，seed 哈希校验通过。
- k2 D→X 下 A/B/S 的部分故障条件无既有 branch，用 uncovered_guard_smt 明确表示，未虚构 NO_ROUTE 契约。
- 新增路径外设备 guard 兼容测试，路径关联测试10项通过；输出器测试2项通过。验证文件 runs/demo_comparison_20261130_201238/all_device_path_validation.json。
- commit / push：未执行。

## 2026-11-30 — 确认不改变求解目标，完成 Stage4_plus 路径化组织

- 用户明确 Stage4_plus 不是重新求“保持路径”的约束，而是按 path 组织既有 branch 子规约。正式流程继续使用 4_plus_path_subspecs.py；独立路径目标代码/测试归档至 experiments/path_goal_not_adopted，试验输出标注 NOT_ADOPTED，不作为交付。
- 新增 forwarding/provenance.py：校验 Stage3/4 scope 与源哈希，对每个 branch 原字段/行公式精确匹配 Stage4 sources，生成 stage4_provenance.json，保留原最终交集公式仅作追溯，不拆解简化后的公式来造约束。
- 重新运行两组 Stage4_plus（未重新运行 Stage1–4、未调用配置投影）：k1 2路径、13个兼容branch；k2 3路径、22个兼容branch；每路径均覆盖全网5设备。共847条 Stage4来源关联。
- 逐项验证所有 branch 的 fields/lines 与 Stage3 原 JSON 完全一致，seed 哈希一致；Stage1–4 全文件前后哈希不变，记录于 stage1_to_4_unchanged.json。path_organization_validation.json 标记 subspecs_recomputed=false。
- 增加来源链完整性/过期/公式变化测试，3项通过；路径关联10项、输出器2项通过。
- commit / push：未执行。

## 2026-12-01 — 按路径兼容 branches 生成逐设备汇总交集

- 用户确认保留 branch 明细，并增加覆盖路径内兼容分支情形的固定配置范围。新增 forwarding/path_intersection.py，复用 Stage4 原 SymbolicIntersection 内核，不重新投影 branch 契约。
- 汇总按配置 owner 分组，与原 Stage4 一致：某设备配置可能受到其他验证设备的 branch 约束，因此汇总收集所有兼容分支中关于该 owner 的目标，而不是仅取该设备本地 seed 的目标。原 branch 子目录仍按验证设备组织。
- 每个 path/device 下新增 field_level_subspecs.txt、line_level_subspecs.txt、intersection.json；path 下有完整 intersection.json；Stage4_plus 根下有 intersection_index.json。保留原 branch/seed/子规约/来源文件。
- k1 两条路径分别汇总8/5个兼容branch；k2 三条路径分别汇总8/7/7个branch；每路径均38字段/16配置行，求交简化均通过原等价性与非空检查。
- 此交集仍是原 whole-branch 契约的保守复用，不是最宽路径保持范围。k2 D→X 下部分路径外设备存在未被既有 branch 覆盖的 guard，branch_coverage_complete=false，缺口继续显式保留，未宣称覆盖全部故障情形。
- Stage1–4 所有文件字节哈希未变。路径限定求交/跨验证设备按owner分组测试1项、Stage4来源校验测试3项通过。验证清单 path_intersection_validation.json。
- commit / push：未执行。

## 2026-12-03 — Stage4_plus 第一版路径配置契约与故障信息接口

- 按用户要求完善 4_plus，基于当前 Q2（sources/demo1_no_d_prepend_20261203/q1）重新运行；未重跑 Stage1–4，未修改 user study UI，未接入 traffic 或反例解释。
- 新增 forwarding/contracts.py：根路径索引与逐路径配置契约 JSON，按配置 owner/字段/行查找；贡献来源关联验证设备、branch 选路、精确共同故障条件和原契约故障域。保留源配置映射及属性释放元数据，不声称因果关系或路径条件下重投影。
- forwarding/paths.py 补充选路快照/真实下一跳/协议等，并修复全网 branch 关联缺少 VRF 过滤；不同设备角色明确分开。
- forwarding/path_intersection.py 继续复用 Stage4 求交内核，适配当前 Q2 中无可编辑参数的 source-command 行；仅接受经来源映射的 literal true 空目标，API 标记 not_editable。
- utils/util_symbolic.py 在求解器输入边界兼容 int_to_bv/int2bv 语法，不改写存储公式；实际 Z3 验证正负样例及引用符号。
- CLI 增加 --vrf/--z3/--timeout，拒绝覆盖非空目录，用临时目录完成全部计算后发布新产物。
- 新产物 runs/q2_4plus_review_20261203/stage4_plus：D→X、D→B→X、D→A→X 三条路径，兼容 branch 9/6/6；每路径5设备、12字段、14行；branch 覆盖完整。路径条件并集覆盖已导出 k≤2 域，不将其表述为新增端到端可达性证明。
- 独立产物核对：21 seed 副本、204贡献公式，98源文件哈希一致；当前 demo_config 与输入配置逐字节一致。接口说明与审查 README 随产物交付。
- commit / push：未执行。
- 最终验证补充：23 项定向测试全通过；额外全量历史测试未通过并在后续旧 Stage3 重投影时中断。单独复核确定旧 symbolic_output_0010 的 r2 seed 与 Stage3 SHA-256 不符，拒绝正常，未修改历史输入；日志随审查目录保存。当前 Q2 真实重跑/独立校验 PASS。

## 2026-12-03 — 持续提升 4_plus：区分语法域与额外状态限制

- 基于用户已修复的动态 LPM/缺失契约检查继续提升；新增 forwarding/target_domains.py，识别完整映射的 prepend 重复次数域，使用真实 Z3 查询区分 syntax_domain_only 与 additional_state_restriction。其他类型显式 not_classified，不推断其合法域。
- 配置项和每条贡献来源均新增 restriction；原公式/availability/source command/branch 信息保留。先验证契约可满足且不超出合法域，再判别合法域内是否还有额外限制；UNKNOWN/超时不接受分类。删除命令明确未支持。
- 接口读取交集时补充 path 节点序列匹配检查。
- 新增6项域分类测试，扩展原接口测试验证错配节点；本轮48项相关测试通过。未运行旧 Stage3/4 集成夹具。
- 真实 Q2 仅重跑4_plus成功：3路径，78字段/行项与旧产物除新增解释元数据外完整相同，98源文件哈希未变；根接口相同。B b-d-x/b-x 为仅语法域，b-s 为额外限制。校验脚本和新产物在 runs/q2_4plus_domain_review_20261203。
- 未修改 user study 界面或其已复制产物；未执行 commit/push。

## 2026-12-03 — 子规约来源与故障条件的紧凑表示

- 新增branch目录stage4_provenance.txt，对应原JSON来源，明确原branch和原全网Stage4公式作用域。
- FaultContexts增加display_condition，逐SAT检查在预算下与完整guard等价，省略预算已隐含的UP链路；组合条件不能由必要状态表示时明确保留完整condition。原故障数据继续保留。
- 表示相关13项测试通过，真实Q2仅重跑4_plus成功，产生21份来源文本，目录runs/q2_4plus_presentation_review_20261203。
- X TARGET行公式额外验证与permit 5.5.5.5/32三个原参数固定等价，未增加通用自然语言化简器。未修改或同步User Study UI；未执行commit/push。

## 2026-12-04 — 仅处理 forwarding 路径上的 branch

- 新增入口 4_plus_forwarding_subspecs.py，跳过路径外设备的 branch 筛选与汇总处理；每条路径输出 forwarding_subspecs.json，不以 intersection 命名。原入口保持全网模式。
- 仅对实际 forwarding-step branches 的字段/行原公式求交，保留这些分支引用的路径外设备配置。没有重新运行 Stage3 投影。
- 13项路径相关测试通过；真实Q2新入口成功，三路径 branch 数2/3/3，D→B→X 的 S community 配置仍由 b-x 贡献。产物和校验脚本在 runs/q2_forwarding_subspecs_review_20261204。
- 补齐用户要求的 4_plus_forwarding 目录，默认写入 WORK/4_plus_forwarding；按路径、配置 owner 输出设备级 forwarding_subspecs.json 和原格式字段/行 TXT，保留路径上 branch 子目录。新真实 Q2 产物在同一审查目录的 4_plus_forwarding/，逐设备分组校验和13项相关测试通过。
- 设备级子规约 TXT 补齐逐项 Branch provenance / Constraint provenance，显示来源设备、branch、原公式、guard、来源 ID 与 branch/Stage4 来源文件路径；设备 JSON 补齐 source_branches。13项测试通过，真实9个设备汇总校验来源链接与文本完整、原公式不变。已更新用户指定审查目录和 Q2/subspecs/4_plus_forwarding，103文件哈希一致，旧目录已备份。
- 按新规则追加路径外已知 empty：路径上结果全部优先保留，只对缺失 target 汇集路径外兼容分支并求交，追加 unrestricted=true 且有可编辑参数的项。保留来源/分析范围，不追加 not_editable 或非空结果。增加防覆盖、冲突贡献、非编辑项、重复追加回归，共14项路径相关测试通过。真实Q2三路径新增字段/行均0，原子规约完整一致；新重跑与校验在 runs/q2_forwarding_empty_review_20261204，审查目录与Q2同步更新并备份。
- 记录式provenance：按用户要求移除额外来源逻辑核验与配置扰动重投影。utils/constraint_provenance.py只做表达式/整数边界规范化匹配，无法细分的化简保留完整输入来源并标明精度；forwarding/lineage.py拼接原源码、branch、symbolic route传播、投影与模型属性/配置依赖。Stage3新增投影输入来源记录。59项相关测试通过，真实Q2的35个目标原公式不变；产物在runs/q2_recorded_provenance_review_20261204/final/4_plus_forwarding，Q2及原审查目录同步更新并备份。前端尚未更改。
