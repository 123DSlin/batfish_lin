# Auto Symbolic-NetSubspec

Symbolic tolerance subspecification pipeline. The input directory contains the
Minesweeper SMT encoding, structured symbolic RIB, and k-pruned symbolic routes.

## Pipeline

Run the four stages in order:

```bash
python3 1_smt_slicer.py symbolic_output_0010 --k 1
python3 2_consistency_checker.py symbolic_output_0010 --k 1
python3 3_branch_simplifier.py symbolic_output_0010
python3 4_branch_intersection.py symbolic_output_0010
```

Or run the complete pipeline with the sequential symbolic runner:

```bash
python3 tools/run.py symbolic_output_0010 --k 1 --workers 4
```

When the work directory also contains `smt_traffic_encoding.smt2`, derive the
failure-aware traffic-engineering subspecification after the control-plane
pipeline:

```bash
python3 tools/run.py symbolic_output_0010 --k 1 --workers 4 --traffic
```

The traffic stage can also be run independently:

```bash
python3 5_traffic_subspecification.py symbolic_output_0010
```

The runner stops immediately if any stage fails. In particular, stages 3 and 4
cannot run after an incomplete or failed consistency check.

`--workers` controls stage-3 branch parallelism. When omitted, stage 3 uses up
to the available CPU count, capped by the number of branches. Workers only read
their branch seed and use isolated temporary directories; the main process
writes the combined reports in the original consistency-report order.

### 1. SMT slicer

Loads the full Minesweeper encoding once and computes one branch-independent
semantic slice per device.  A slice contains the device's import, protocol-best,
overall-best, and forwarding equations; every directly connected peer's export
toward the device; and the transitive configuration, failure, and SSA
dependencies.  Peer best-route records are declarations at the slice boundary
and are bound later by each branch seed.

After slicing, the exact `RouteBinder` used by Stage 2 audits every k-feasible
MAIN branch against the completed device slice.  Branch requirements never
enlarge the slice. Branches on the same device therefore reuse the same device
semantics; only their seed contexts differ. The global file is only the
deduplicated audit union of the device slices; later stages consume the
per-device files.

```text
1_sliced_device_smt_encoding/
  sliced_smt_encoding.smt2
  sliced_<router>_smt_encoding.smt2
```

### 2. Consistency checker

Builds one seed for every property-relevant, k-pruned MAIN branch at every
router participating in an enabled protocol session, and requires all eligible
branches to be `SAT` before subspecification calculation. Routers outside the
enabled session topology are not treated as verification targets. A checked
router with no released configuration target remains in the report with empty
field- and line-level output.

```text
2_consistency_check/
  seeds/<router>/seed_<branch>.smt2
  consistency_report.txt
  consistency_report.json
```

### 3. Branch simplifier

Projects every checked symbolic branch directly to field- and line-level
configuration constraints. Failure variables remain symbolic; no concrete
failure assignments are enumerated and no branch intersection occurs here.

Stage 3 computes line contracts first, then follows SpecLens's line-to-field
processing: IP/mask remain free together and other configuration coordinates
are fixed to their original values. Each specialized candidate must be exactly
equivalent to the complete symbolic field projection. If field and line route
observations differ, or equivalence is not proved, direct symbolic projection
is retained. No original-value equality is inserted when a target disappears
during simplification. This preserves symbolic failure quantification and does
not add CIDR source-command constraints or tie mask to the separately pinned
length. See [the compatibility notes](docs/SPECLENS_PREFIX_FIELD_ALIGNMENT.md).

Use `--workers N` (or `-j N`) to cap concurrent branch calculations.

```text
3_branch_subspecs/
  branch_subspecs.txt
  branch_subspecs.json
  <router>/
    field_level_subspecs.txt
    line_level_subspecs.txt
    branch_subspecs.json
```

The projection reuses AutoNetSubspec's configuration domains, normalization,
IP/mask grouping, and output format. A normalized result is accepted only after
an exact symbolic equivalence check. Structured output retains branch guards,
seed hashes, route-attribute bindings, and atom-level constraint provenance.

### 4. Branch intersection

Within each verification router, intersects all branch-local formulas for each
field or configuration-line target. The output distinguishes the verification
router from the configuration owner and preserves every contributing branch.

```text
4_final_subspecs/
  final_subspecs.txt
  final_subspecs.json
  <router>/
    field_level_subspecs.txt
    line_level_subspecs.txt
```

Every simplified intersection is checked for exact equivalence using an
`UNSAT` disagreement query. Integer output retains meaningful configured
thresholds, such as `local-pref < 200` rather than `local-pref <= 199`.

### 5. Traffic-engineering subspecification

The traffic SMT encoding already contains the control-plane forwarding branches
inside its symbolic load expressions. Stage 5 substitutes away the auxiliary
load variables, universally quantifies the encoded failure variables under the
failure budget, and eliminates those variables separately for each link-capacity
property. It then intersects the link-local projections into an exact joint
constraint over all selected SR candidate-path weights.

The stage also derives one localized slice per weight by pinning every other
weight to its original value. Both every link projection and the final
intersection are accepted only after an `UNSAT` disagreement check.

```text
5_traffic_subspecs/
  traffic_subspecs.txt
  traffic_subspecs.json
  joint_weight_subspec.smt2
```

See [`docs/SYMBOLIC_CONSISTENCY_DESIGN.md`](docs/SYMBOLIC_CONSISTENCY_DESIGN.md)
and [`docs/SYMBOLIC_SUBSPEC_REUSE_AUDIT.md`](docs/SYMBOLIC_SUBSPEC_REUSE_AUDIT.md)
for the formal construction and reuse boundary.

## Traffic symbolic development

- [更新与推送记录](RECORD.md)
- [Flow forwarding 技术设计](docs/FLOW_FORWARDING_DESIGN.md)

- [Guarded forwarding 实现设计与里程碑](docs/GUARDED_FORWARDING_IMPLEMENTATION.md)

Guarded forwarding 路径关联的当前入口为 `6_guarded_forwarding.py`，只读取已有 branches 与 Stage 3 契约，不依赖展示用 forwarding.json，也不调用 Stage 4 intersection。当前支持直连 eBGP/接口 IP 路径；SR 尚未接入。参数与验证见上述实现说明。

### Stage4_plus 配置子规约接口（2026-12-03）

[接口 v1](docs/STAGE4_PLUS_CONTRACT_INTERFACE.md) 支持选择路径后按配置 owner / 字段 / 行读取子规约，并关联选路与精确符号故障条件。保持原 whole-branch 契约，不计算 traffic 或反例。真实 Q2 新产物和复核入口见 [审查目录](runs/q2_4plus_review_20261203/README.md)。CLI 的 `--output` 现在要求新目录或空目录，完整计算后才发布结果。
