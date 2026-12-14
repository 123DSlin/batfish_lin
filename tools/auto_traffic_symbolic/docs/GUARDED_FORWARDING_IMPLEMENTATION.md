# Guarded branch path 实现说明

更新：2026-11-29。

## 输入与输出

输入是已有工作目录：symbolic_route.json、邻接/接口等已有结构化导出，以及 3_branch_subspecs/branch_subspecs.json 和对应 seed。命令参数指定 flow ID、source、destination、final node、VRF、k；没有 forwarding.json 输入。

```sh
python3 6_guarded_forwarding.py WORK_DIRECTORY --k 1 --flow-id F1 \
  --source x --destination 5.5.5.5/32 --final-node d \
  --output /tmp/F1_guarded_paths.json
```

以上是命令格式；必须有匹配且未过期的真实 Stage 3 产物才可运行。

输出路径记录包含 path、condition_smt、edges、branches（candidate ID、guard、provenance、seed/hash、fields、lines）和 outcome；根级记录原始报告及 symbolic_route 的哈希。字段/行公式逐 branch 保留，不做合取、不做 intersection、不视为联合修改保证。

## 实现文件

- forwarding/paths.py：BranchPaths，读取已有 RIB/契约并进行符号路径组合。
- 6_guarded_forwarding.py：独立 CLI；未修改既有 runner、Stage 3 或 Stage 4。
- tests/test_guarded_branch_paths.py：7 个独立语义/来源检查。

## 逻辑

索引键是 (router, VRF, destination, candidate_id)，不只按 candidate ID 关联。要求 Stage 3 PASS、预算匹配、seed 实际哈希匹配。用 Z3 核对 RIB guard 与报告 guard 一致、failure domain 一致。

DFS 按需访问设备，每步合取已有 branch guard 与当前路径条件，只保留 SAT 组合；使用同一声明的故障变量和 D_k，不枚举 F，不做全网 branch 笛卡尔积。对子规约只取当前路径所用 branch 的 fields/lines。

unknown/timeout 和资源上限失败不产出成功结论。仅为关联缺口产生 NO_EXISTING_BRANCH 诊断，不创建 NO_ROUTE branch、不产生“无路由子规约”。现有 loop/discard 等终止信息会标出，但本功能不证明全故障域可达性。

## 已支持与边界

支持现有 consistency adapter 约定下的直连 eBGP（AD=20 且 nextHopIp=receivedFromIp）、明确出接口和本地 Connected/Local 终止。直连 eBGP 的邻居接口来自已有邻接表；递归下一跳不按 previousRouter 猜测。CONNECTED 到指定 final_node 标记交付，非 final_node 标记 LOCAL_OTHER。

当前 trace 仅接受 IP，SR 明确拒绝；不宣称 Q3 的 F2 已支持。下一步需接入真实 SR lookup/label-stack 及已存在的 branch 来源，在不虚构 MAIN branch 的前提下关联契约。接口拓扑缺失、递归下一跳等产生 UNSUPPORTED。association_complete 仅表示本次路径关联是否完成，不表示可达性性质成立或所有已有 contracts 联合成立。

路径记录可以有重叠 guard（例如未来多路径），不宣称它们是互斥网络情形。目的需要与 Stage 3 destination 上下文一致；本实现不分割前缀内部的不同转发区域，也不额外证明旧导出 branch guard 的互斥性/完整性。这些输入能力不能仅靠路径追溯补全。

## 验证记录

```sh
python3 -m unittest discover -s tests -p test_guarded_branch_paths.py -v
```

7 tests PASS：共同 F 下剪掉不兼容分支、准确保留路径上的契约、拒绝过期 seed、拒绝缺失契约、预算不匹配、已有 branch 缺口、递归与 SR 不猜测。

测试采用独立的小拓扑/契约 fixture 和实际 Z3，未声称运行完整 Stage 1–4。历史 symbolic_output_0010 直接执行因 seed hash 不一致退出，这是过期输入检测，不是成功的集成验证。未修改历史报告以绕过校验。尚需新鲜产物的端到端测试、SR 接入和 Q3/Q4 对照。

## 2026-11-30 真实案例执行

Q3/Q4 新导出分别完成，位置与验证见 ../../auto_traffic_symbolic/runs/userstudy_20261130_190206/README.md。旧 seed 已不再复用。当前阻点位于 Stage 1 的 IS-IS slice/binder 适配，尚无新 Stage 3 契约供路径关联使用；不可将导出成功写成端到端成功。详细日志与断言样例随运行目录保留。

## 2026-11-30 BGP-only 集成结果

有效目录 runs/userstudy_20261130_191724（项目根下）。Q3/Q4 Stage 1–3 及 F1 paths 均通过，分别 7/10 个 branch、2/3 条 guarded paths。不存在旧 seed 复用问题。physical topology 不用于扩展 BGP 会话 scope；host 与 /32 使用同一查询键。9 项回归测试通过。

Q3 required F2 的 SR 契约在 BGP-only 模型中缺失，不能将当前结果称为 Q3 全 flow 关联已完成。详细 validation.json 与 README 随运行目录保留。

## k≤1 / k≤2 双层呈现

新增 tools/render_demo_reports.py，直接从 Stage 4 final_subspecs.json 和路径 JSON 渲染完整 Markdown，提供原有 intersection 与路径/设备/branch/契约两层视图。报告入口为 runs/demo_comparison_20261130_194546/README.md。路径不作 intersection。

Stage 3 增加两项精确预处理：单地址目标域固定目的常量；仅在顶层明确存在 0≤i≤1 和 up=(i=0) 的定义时以 ite(up,0,1) 替换冗余 existential i。故障变量保留，非单地址前缀仍保留目的量词。专项测试在 tests/test_singleton_destination.py。

## 路径原生文件布局（按用户最终要求）

运行 6_guarded_forwarding.py 输出 D_to_X_paths.json 时，同时生成 D_to_X_paths/：

```text
D_to_X_paths/
  index.txt
  index.json
  path_001_d_x.txt
  path_001_d_x.json
  path_001_d_x/
    01_d/
      branch.txt
      branch.json
      field_level_subspecs.txt
      line_level_subspecs.txt
    02_x/
      branch.txt
      branch.json
      field_level_subspecs.txt
      line_level_subspecs.txt
```

每条路径独立文件指向各设备的 branch 和原生格式字段/行契约。原先每设备的 Stage 4 intersection 继续保留。此输出是可消费的分层产物，不依赖 Markdown 报告；工具模块 forwarding/output.py，验证 tests/test_path_subspec_output.py。

## 最终流水线与目录（2026-11-30，取代此前布局）

```text
run/
  stage1/
  stage2/                 # 原始 branch seeds
  stage3/                 # 每个 branch 求得的契约
  stage4/                 # 原逐设备 intersection
  stage4_plus/
    index.txt
    index.json
    forwarding_paths.json
    path_001_d_x/
      path.txt
      path.json
      01_d/
        branch.txt
        branch.json
        seed.smt2
        field_level_subspecs.txt
        line_level_subspecs.txt
      02_x/                # 同样的五种文件
```

Stage4_plus 命令入口 4_plus_path_subspecs.py，输出器会复制实际 Stage2 seed 并检查哈希，非仅记录 seed 路径。每路径文件夹内保存自己的设备/branch/seed/契约，无路径间 intersection。新全流程 k1/k2 结果位于 runs/demo_comparison_20261130_201238 的索引。

## Stage4_plus 全设备语义（最新，覆盖前文仅沿途设备说明）

每 path 文件夹包含全网所有验证设备，而非仅 forwarding 路径上的设备。结构为 path_XXX/a/<branch-name-id>/{branch.txt,branch.json,seed.smt2,field_level_subspecs.txt,line_level_subspecs.txt}；B/D/S/X 相同。

一个设备在 path guard 下可能有多个兼容 branch，均独立保留及其共同条件，不进行交集；它们并非同时成立。device_context.json 记录未被既有 branch 覆盖的条件，不能将缺失当成 unrestricted 或虚构契约。Stage3 原始 branch 契约直接引用，没有在更窄路径条件下重新求解。

## 已确认的 Stage4_plus 操作边界（最新）

只重组既有求解结果，不改变目标，不进行路径保持投影。Stage3 为完整 branch 契约来源；Stage4 的 sources 用于建立追溯。Stage4_plus 仅做故障 guard 兼容性 SAT 检查与文件/来源校验。

每 path 下全设备的兼容 branches 分开保存，字段/行公式逐字保留。新增每 branch 的 stage4_provenance.json，记录原 branch 公式到 Stage4 交集的来源关系；多个 branches 不在本阶段求交。index.json 显式记录 operation=reorganize-existing-branch-contracts-by-path 与 subspecs_recomputed=false。

独立“路径目标重新求解”试验已归档至 experiments/path_goal_not_adopted，不接入当前流水线。

## 2026-12-01：原 branch 明细 + 路径内逐设备汇总

用户已确认：Stage4_plus 除原分支明细外，对路径兼容的 branches 求汇总交集。复用 Stage4 求交/等价性检查内核，不改变或重新求解 Stage3 原契约。

```text
stage4_plus/path_001_d_x/
  intersection.json                 # 本路径全部目标及贡献分支
  a/                               # 全网每个设备都有
    device_context.json             # 该验证设备的兼容分支与覆盖缺口
    field_level_subspecs.txt         # 配置 owner=A 的汇总交集
    line_level_subspecs.txt
    intersection.json               # 汇总公式、来源、范围
    <branch-name-id>/               # A 作为验证设备的原分支
      branch.json
      branch.txt
      seed.smt2
      field_level_subspecs.txt
      line_level_subspecs.txt
      stage4_provenance.json
```

与原 Stage4 一致，设备汇总按配置 owner 分组，branch 子目录按验证设备分组，二者不混同。求交仅包括与 path guard 兼容的既有 branches；原 whole-branch 范围仍可能导致保守约束。intersection 的 PASS 仅表示公式精确且非空，branch_coverage_complete 单独表示既有分支是否覆盖该路径的故障域；false 不得读成全故障保证。
