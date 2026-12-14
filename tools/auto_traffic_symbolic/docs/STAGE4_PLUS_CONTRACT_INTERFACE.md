# Stage4_plus 路径配置子规约接口 v1

2026-12-03。基于现有 Stage3 whole-branch 契约求路径内交集；不改变投影目标，不计算 traffic，不生成反例，不修改 user study 界面。

## 运行

在项目根目录运行：

```sh
.venv/bin/python auto_traffic_symbolic/4_plus_path_subspecs.py WORK \
  --k 2 --source d --destination 5.5.5.5/32 --final-node x \
  --timeout 60 --output NEW_OUTPUT
```

WORK 必须包含同源 Stage3、Stage4、seed、symbolic_route 和拓扑导出。`--vrf` 默认为 default；`--z3` 可指定求解器。output 必须是新目录或空目录，以免旧产物与新结果混杂。全部计算完成后才发布目录；失败时不留下成功接口。接口中的 PASS 表示计算完成，association、branch coverage 和 outcome 分别判读。

## 读取方式

1. 读取根 `configuration_contracts.json`，通过 `paths` 展示可选择路径。
2. 选择路径后读取 `paths[i].contract_file`。
3. 使用 `devices[config_owner].fields[target]` 或 `.lines[target]` 查询原配置标注的子规约。
4. 每项 `contributions[].context_id` 指向本路径的 `selection_contexts`，关联验证设备、选中路由和故障条件。
5. 原 `constraint_provenance` 保留最终公式原子与来源的关系。它是逻辑来源，不是必要原因或反例。

原 branch/seed/field_level_subspecs.txt/line_level_subspecs.txt、逐设备和逐路径 intersection.json 都继续保留。根接口额外带输入哈希，逐路径接口带 intersection 文件哈希。

## 故障上下文

`fault_context` / `path_fault_context` 包含：

- `condition_smt` 和 `condition_ast`：包含预算的精确条件，化简经 UNSAT disagreement 检验。
- `link_states.required_up`、`required_down`：SAT 检查证明的必要链路状态。
- `link_states.variable`：该条件下两种状态各自均可发生，**不代表这些链路可以独立任意组合**。组合约束仍以完整 condition 为准。
- `includes_no_failure`：无故障赋值是否属于此条件。

根 `failure_model.links` 提供变量 ID、端点、SMT 符号和 UP/DOWN 极性。无需枚举全部故障集合。

路径条件用于筛选 compatible branches；贡献上下文的条件是 path guard 与 branch guard 的合取。`original_contract_domain_smt` 单独保留原 branch 的完整故障域。子规约没有在较窄共同条件下重新投影，因此不能将共同条件冒充该契约的精确生成域。

## 选路与配置契约

- MAIN 的原始 `selection_guard` 只表示同前缀 RIB 选路。路径追踪额外应用动态最长前缀匹配：短前缀仅在覆盖查询的更长前缀均未选中时转发。原 branch guard 保持不变，路径 branch 的 `forwarding_guard_smt` 保存实际查表条件。
- 对非主机目的前缀，若到达的设备存在可行的、更具体的子前缀，查询可能跨多个转发区域，当前明确报错要求地址分区；不输出一条代表整个网段的推测路径。
- 全网兼容分支以当前 RIB 为枚举源；兼容分支缺少 Stage3 契约时拒绝发布结果。故障域覆盖不能替代分支契约完整性检查。全网配置义务仍按原 RIB branch guard 筛选，保持 whole-branch 保守复用语义。

- `forwarding_steps` 按实际转发顺序记录设备和 context；`selection_contexts` 包含全网兼容 branches。
- `selection` 包含协议、前缀、selected peer、实际下一跳、出接口和动作。路由传播 provenance 与实际数据路径分开保存。
- `reference_route_attributes` 是原始快照；每项 projection 中保留释放的属性观测，不宣称所有属性数值都必须固定。
- 设备容器按配置 owner 分组，context 的设备为验证设备，二者可能不同。
- fields 是单字段修改；lines 是同一行内已编码参数联合修改。其他配置固定。不同字段或路径的允许范围不构成任意联合修改保证。
- `source_command` 来自 Stage3 原映射（或其 projection 映射），包括原命令、行号、source_fields、compilation、limitations。
- `availability` 为 constrained / unrestricted / not_editable。原导出中 `configs=[]` 的固定引用命令明确为 not_editable；其原始 true 不是任意编辑许可。字段缺失表示未表示，不能推断无限制。

## 覆盖

每设备与每路径保留 branch_coverage_complete；未覆盖的域以 uncovered_fault_context 给出。未覆盖不补造 NO_ROUTE 契约。`reachability_proved=false`：本阶段没有重新证明完整可达性。路径可能有重叠条件，不宣称全网兼容 branches 同时成立。

## 本轮审查产物

`../runs/q2_4plus_review_20261203/README.md` 记录真实 Q2 输入、运行结果、验证和示例。当前是直连 eBGP/接口 IP 能力范围，SR/递归下一跳关联仍维持原有边界。

## 2026-12-03：prepend 合法域分类（兼容 v1 的新增字段）

配置项及其每条 contributions 新增 `restriction`，保留 constraint、availability 和来源公式原值。消费者可优先读取 restriction 来解释“有约束”的原因：

- `syntax_domain_only`：契约与保留 prepend 命令的合法重复次数域 `count >= 1` 等价，在此域内没有额外状态限制。
- `additional_state_restriction`：契约在该域内进一步收紧。只描述原 whole-branch/路径汇总契约，不证明某个具体故障下该限制必要。
- `not_editable`：没有已编码可编辑参数。
- `not_classified`：未分类。不能据此推断存在或不存在额外状态限制。

目前只识别有完整 source-command 映射、单 Int 参数、原 ASN 重复次数、identity compilation 的 prepend 命令。其他类型不根据阈值猜测合法域。删除命令仍不在该操作范围内；接口有 deletion_supported=false。

每项分类独立检查：契约可满足、契约越出合法域的查询 UNSAT、合法域内但不满足契约的查询为 SAT 或 UNSAT。UNKNOWN、超时、输入错配立即失败。每次加载 seed 均重查哈希，包含缓存命中情况。该分析不修改 Stage3 或重新投影。

此外，读取路径交集时增加节点序列核对，避免仅凭相同 guard 关联另一条路径的交集文件。审查产物见 `../runs/q2_4plus_domain_review_20261203/README.md`。

## 紧凑故障条件与来源文本

每个 fault context 新增 display_condition。若精确条件在共享预算下等价于必要故障/正常链路的合取，kind=link_states_with_budget，使用 required_failed/required_up 展示。删除预算已隐含的 UP 条件前逐项检查等价性。其余链路只允许在预算约束下变化，不代表无条件任意组合。

若存在 OR 等组合关系且必要状态不足以表示完整条件，kind=combined_condition，保留完整条件，不把必要链路列表冒充完整条件。原 link_states 和 condition_smt 继续保留。

branch 目录新增 stage4_provenance.txt，为 JSON 的可读对应物，注明原 branch 公式和原全网 Stage4 交集；后者不是当前路径内交集，不应混用。新增文件不改变任何子规约。

## 2026-12-04：仅处理路径上 branch 的脚本

新增入口 `4_plus_forwarding_subspecs.py`，参数与原入口的 work、k、source、destination、final-node、vrf、output、z3、timeout 一致。优先完整保留 trace 中 forwarding-step branches 的子规约，再从路径外兼容 branch 补充已知 empty。每个 `path_*` 目录生成 `forwarding_subspecs.json`。仍按配置 owner 分组：例如 D→B→X 中 B 的 `b-x` 分支引用 S 的 community 配置，这项路径外配置及其约束继续保留。

文件包含 `fields`、`lines`、逐项 `sources`/`constraint_provenance`，以及选中的 `source_branches`、路径 guard 和 Stage3/4 来源哈希。复用现有 Stage4 求交器执行等价与 SAT 检查；不是从全网结果中仅删除来源标签，也没有在更窄的路径故障条件下重新投影。未出现的配置项不能解释为任意修改许可，字段/行编辑范围与原接口相同，`reachability_proved=false`。

该入口读取已有 Stage3 子规约，不重新计算 Stage3 投影。原 `4_plus_path_subspecs.py` 保留全网兼容分支计算方式；两个入口各自输出到独立目录。

默认输出目录为 `WORK/4_plus_forwarding`，也可通过 `--output` 指定新目录。目录沿用原 Stage4_plus 的组织方式：

```text
4_plus_forwarding/
  index.json / index.txt / forwarding_paths.json
  path_002_d_b_x/
    path.json / path.txt / forwarding_subspecs.json
    d/  b/  x/  s/
      forwarding_subspecs.json
      field_level_subspecs.txt
      line_level_subspecs.txt
      <branch_name>_<candidate_id>/  # 只有该设备有路径上 branch 时才存在
        branch.json / branch.txt / seed.smt2
        field_level_subspecs.txt / line_level_subspecs.txt
        stage4_provenance.json / stage4_provenance.txt
```

每路径的设备目录包括路径设备以及被选定 branch 引用的配置 owner。S 目录存放 `b-x` 所贡献的 S 配置子规约，不生成 S 自身的 branch。没有已编码配置项的路径设备仍有设备级文件，字段/行列表为空。路径汇总的 `device_files` 提供逐设备 JSON/TXT 文件引用。

设备级字段/行 TXT 在每项子规约下直接展示 Branch provenance 和 Constraint provenance：来源设备/branch、provenance/candidate ID、原 guard、原公式、seed 哈希，以及每个结果约束原子的来源 ID。相对路径指向实际 branch.txt 和 stage4_provenance.txt；后者是原全网 Stage4 来源记录。设备 JSON 新增 source_branches，保存此设备配置所依赖的来源分支及文件引用。路径故障条件在文本头部展示，原 branch guard 单独保留，不将二者混为新的投影域。

补充 empty 的规则：字段和行分别按 target 判断，路径结果始终优先。仅对缺失 target 汇集路径外兼容分支中所有已表示的贡献并求交；只有 `unrestricted=true` 且 `configs` 非空才追加。非空结果和无可编辑参数的命令不追加，也不覆盖已有结果。追加项标为 `origin=supplemental_off_path_empty`，在 JSON/TXT 保留来源和分析范围，缺失分支中的 target 不自动解释为 true。`supplemental_empty_counts` 记录追加数量；`forwarding_branch_count` 是原路径分支数，`branch_count` 包含实际参与输出的补充来源。没有符合条件的项时仅记录零计数。只导出原路径分支及真正提供补充项的路径外来源分支。

## 记录式 provenance（不新增逻辑核验）

Symbolic route 原有 provenance 未丢失。新增的是投影、求交和化简输出到原有记录的关联。

- Stage3 新生成的 projection.derivation_provenance 保存投影方法、输出、参数域、释放参数/属性、seed断言输入索引以及固定配置输入。只记录已有计算，不额外求解。
- Stage4 每条 constraint_provenance.derivation 按表达式一致性或 Int 严格/非严格边界的确定性归一化，指向对应来源原子。布尔动作、前缀/位运算、等式、复合表达式均保留原表达式。如果通用化简改变了结构，记录完整目标合取的输入来源，attribution_scope=whole_target_conjunction；不声称已获得最小充分或必要原因集合。
- key subspec 的 branch_lineage 连接源码命令、原来源原子、投影元数据、固定配置输入、seed断言引用、选中路由及其 route_contributions（包含原 symbolic route provenance）。model_context 保存引用目标/依赖属性的原SMT表达式，以及这些表达式直接使用的配置符号和源码映射。
- 配置关联来自符号与赋值/比较表达式，不通过数值相同猜测。model_context 是模型依赖/比较上下文；不是单个边界的精确因果归属。没有记录的中间推导不补造，不额外调用SMT核验或改变配置再投影。

该实现不改变原有子规约计算及其已有一致性/等价检查。provenance 模块自身不调用求解器。新来源信息同时覆盖字段、整行及追加empty；empty虽无结果原子，仍保留其分支与投影来源。
