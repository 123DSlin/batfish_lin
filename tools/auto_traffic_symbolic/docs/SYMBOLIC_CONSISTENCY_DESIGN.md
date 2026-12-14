# Symbolic Seed Consistency Design

## 1. Paper semantics

For every symbolic-route branch that survives the at-most-`k` pruning, build a seed encoding

```text
Seed(d, p, b) = DeviceEncoding(d, p) AND BranchContext(d, p, b)
```

`BranchContext` contains the six components in Figure 5 of the tolerance paper:

1. the device-level SMT encoding;
2. the device control-forwarding state;
3. the selected symbolic route at the device;
4. the predecessor symbolic route at the selected peer;
5. candidate symbolic routes at the other connected peers, together with their local link state;
6. the local link state to the selected peer.

The consistency condition is not a comparison between two reports. For every
concrete failure assignment `F` covered by the branch guard and the at-most-`k`
budget, it is the realizability query

```text
SAT(DeviceEncoding(d, p) AND BranchContext(d, p, b) AND FixFailures(F))
```

Equivalently, Stage 2 establishes `forall F. guard(F) AND budget(F) => exists
device_state. Seed(F, device_state)`. At this stage every configuration field remains pinned to its original concrete value. Releasing a
target field `h` happens only after all applicable branches pass consistency.

The gate is global for the selected property scope. Its router set is the set
of endpoints in the enabled protocol-session topology, not every hostname and
not only the reachability ingress:

```text
all branches SAT -> continue to release h and derive branch-local subspecifications
any branch UNSAT/UNKNOWN/unbound -> stop; do not derive a subspecification
```

Every in-scope session router is checked even when projection later finds no
configuration target. Such a router has a valid seed/check result and an empty
subspecification output; it must not be silently removed before seed construction.

No inconsistent branch is silently deleted. A branch that passed at-most-`k` pruning but fails this
check indicates a construction, export, or semantic-alignment problem.

## 2. Stage-1 device-slice contract

Stage 1 no longer uses `0_properties_variables.txt`, a concrete
`reachable_<router>` property, or symbolic branches as its slicing roots. It
parses and normalizes the full Minesweeper encoding once, obtains the complete
direct-neighbor relation from `0_ebgp_neighbors.txt`, and builds one fixed
semantic scope per device.

For device `d`, that scope contains every peer's export toward `d`, all of
`d`'s import/protocol-best/overall-best/forwarding equations, and the transitive
configuration, local-failure, and SSA dependencies. A peer's OVERALL_BEST and
control-forwarding records are declarations at the boundary: branch seeds bind
their values, and Stage 1 does not merge the peer's import/best computation into
`d`'s slice.

Only after the device slice is complete is the exact `RouteBinder` used by
Stage 2 evaluated for all k-feasible MAIN branches. Its union of binding symbols
is a fail-closed audit contract and never enlarges the slice. Current-device
route and CF requirements must occur in retained equations; every other binding
symbol must already be declared by the independently constructed semantic
scope. Stage 1 also fails if a routing-relevant assertion cannot be classified.

```text
Full normalized device encoding (parsed once)
  + direct-neighbor/interface inventory
        -> branch-independent sliced_<router>_smt_encoding.smt2

symbolic_route.json + k + RouteBinder
        -> post-slice branch coverage audit
```

Every branch on a device reuses that one device slice. There is no per-branch
slicing. `sliced_smt_encoding.smt2` is only the deduplicated audit union of all
validated device slices and is not an input to Stage 2.

## 3. Machine-readable symbolic-route contract

The readable `symbolic_route_k_pruned.txt` remains a report for humans. It must not be parsed as the
semantic input because it does not expose all route attributes or branch relationships.

Batfish/Minesweeper already provides the versioned, lossless `SymbolicControlPlaneExport` schema
and now writes it as `symbolic_route.json` in symbolic mode. It includes typed route attributes,
guard ASTs, link identities, candidate IDs, contributions, sessions, and parent dependencies. The
checker consumes this JSON and applies the same configured at-most-`k` constraint directly to its
guard ASTs. `symbolic_route_k_pruned.txt` is an audit report, not a parser input. Its relevant
contract is:

```json
{
  "schemaName": "batfish-minesweeper-symbolic-control-plane",
  "schemaVersion": 2,
  "guardVariables": [
    {
      "variableId": "r1_r4",
      "kind": "LINK_AVAILABILITY",
      "link": {"firstRouter": "r1", "secondRouter": "r4"},
      "polarity": "UP"
    }
  ],
  "candidates": [
    {
      "candidateId": "stable deterministic id",
      "router": "r4",
      "vrf": "default",
      "prefix": "10.0.0.0/24",
      "plane": "MAIN",
      "protocol": "BGP",
      "route": {
        "routeType": "org.batfish.datamodel.Bgpv4Route",
        "attributes": {
          "network": "10.0.0.0/24",
          "administrativeCost": 20,
          "localPreference": 100,
          "metric": 0,
          "communities": []
        }
      },
      "selectionGuard": {
        "ast": {"operator": "VARIABLE", "variableId": "r1_r4"},
        "simplified": "r1_r4"
      },
      "contributions": [
        {
          "id": {"messageId": "...", "sender": "r1", "receiver": "r4"},
          "provenance": {
            "previousRouter": "r1",
            "currentRouter": "r4",
            "originRouter": "r1",
            "routerPath": ["r1", "r4"]
          }
        }
      ]
    }
  ]
}
```

Attributes must be exported from typed Batfish route objects. The `_route` display string is not a
stable field-level interface.

## 4. Symbolic pipeline modules

The repository exposes only the four-stage symbolic pipeline. The consistency
checker is stage 2:

```text
2_consistency_checker.py <symbolic_output_dir> --k K
consistency/
  branch_loader.py   # structured RIB, topology, and interface inventory
  guard_encoder.py   # guard AST and at-most-k encoding
  route_binder.py    # symbolic-route to device-record bindings
  seed_builder.py    # seed composition
  checker.py         # all-branch Z3 gate
  report.py          # concise text plus complete JSON report
```

Generated artifacts use only one device directory level:

```text
2_consistency_check/
  seeds/
    r1/seed_r1.smt2
    r2/seed_r2-r1.smt2
  consistency_report.txt
  consistency_report.json
```

## 5. Binding rules

For device `d`, selected peer `q`, and the local interface `i(d,q)`:

- control forwarding: bind every current-device or peer CF symbol referenced by
  the device slice to the disjunction of all complete MAIN-RIB guards selecting
  that interface. This binds the full selected next-hop set, supplies the peer
  loop-prevention state consumed by import equations, and does not assume
  exactly one next hop;
- selected route: bind `OVERALL_BEST_d_*` to the branch attributes; a proven
  local CONNECTED origin additionally binds `CONNECTED_BEST_d_*` explicitly;
- selected candidate:
  bind `BGP_IMPORT_d_i_*` (or the corresponding protocol import variables) to the selected route;
- predecessor:
  bind the selected peer's `OVERALL_BEST` record to the matching typed MAIN
  predecessor route; the retained Minesweeper equations derive its export;
- other peers:
  bind each peer's `OVERALL_BEST` record to the disjunction of its complete
  selected MAIN candidates covering the property destination and bind every
  candidate's attributes under its guard. Candidates whose selected next hop
  is the current device remain part of the peer's true `OVERALL_BEST`; the peer
  control-forwarding boundary is bound from those guards so the retained
  Minesweeper equations reject an immediate return during import/export;
- selected link:
  assert symbolic `link_up(d,q)` for the selected peer; the link-state bridge
  maps every symbolic link guard to the corresponding Minesweeper
  `FAILED-EDGE` state in both directions.

Every binding is sort-checked. Missing variables, ambiguous peer/interface
mappings, unsupported attributes, or unresolved predecessor/candidate
references produce an error and fail the global gate. They must not be
approximated silently.

Only concrete `FAILED-EDGE` pins corresponding to the structured symbolic guard
inventory are released. Interface-local and device-failure pins remain fixed.
Each retained Minesweeper failure variable is bridged to its symbolic guard;
remote symbolic links still participate in the global at-most-`k` budget.

### Locally originated CONNECTED routes

A locally originated CONNECTED route has no routing-protocol import or selected
peer. Its existence is established by the parsed interface, not by a BGP/OSPF
adjacency. The compatibility adapter is intentionally narrow:

1. require protocol and typed route class `ConnectedRoute`;
2. require `currentRouter = originRouter = router` and `routerPath = [router]`;
3. require the contribution sender and receiver to be that router;
4. require the route network to match the branch prefix;
5. require `nextHopInterface` to exist in `0_interfaces.txt`;
6. only then remove the exact incompatible Minesweeper assertion
   `CONNECTED_BEST=false`, if present;
7. explicitly bind `CONNECTED_BEST.permitted=true`, its prefix length, and the
   selected `OVERALL_BEST` attributes before invoking Z3.

The branch is not skipped or accepted by exception. A malformed provenance,
unknown interface, missing device variable, `UNSAT`, `UNKNOWN`, or solver error
still fails closed. A physical-interface CONNECTED branch also keeps the link
guard exported in `symbolic_route.json`; the R1 loopback origin in output 0010
has guard `true`.

## 6. Check scope

The checker resolves every device from `0_hostnames.txt` and every property
destination from `0_dst_ips.txt`, then retains every non-LOCAL MAIN selection
branch whose prefix covers the destination. The exported `selectionGuard`
already includes route selection and failure-dependent prefix fallback, so the
checker must not apply a second static longest-prefix filter. Router and prefix
CLI arguments are debug-only filters.

Before seed construction it must require:

- at least one matching MAIN branch for every device/destination;
- each selected branch has a complete predecessor/candidate closure;
- every referenced device has a device slice;
- branch IDs and link/interface mappings are unique.

## 7. Result semantics

Each branch result is one of:

- `SAT`: device encoding realizes the symbolic routing outcome;
- `UNSAT`: semantic inconsistency; include a named-constraint unsat core;
- `UNKNOWN`: solver could not decide; fail closed;
- `ERROR`: branch context could not be mapped completely or the solver failed;
  fail closed.

`consistency_report.json` contains all branch IDs, guards, devices/prefixes,
selected peers, solver times, diagnostics, and unsat cores. The terminal and
`consistency_report.txt` show a concise summary. The next pipeline stage accepts
only `status = "PASS"`.

## 8. Current verified fixture

`symbolic_output_0010` contains four device scopes for destination
`10.0.0.0/24`. Under at-most-one link failure, ten MAIN branches are discovered,
seven survive pruning, and all seven seeds are solved. The R1 loopback CONNECTED
branch exercises the local-origin adapter and remains an ordinary SAT-gated
branch.

## 9. Branch-local subspecification stage

Stage 3 is a separate symbolic entry point:

```text
3_branch_simplifier.py <symbolic_output_dir> [--workers N]
```

It first requires the unfiltered global stage-2 report to be `PASS`, with every
eligible branch checked and `SAT`. A debug-filtered report cannot open this
gate. The symbolic branch guard and the at-most-`k` formula remain symbolic in
the seed; stage 3 never expands them into concrete failure assignments.

For field-level calculation, every `Config_*` equality in every branch seed is
handled independently: stage 3 keeps all other configuration fields and seed
components fixed, and releases only the target field `h`. For line-level
calculation, it groups fields with the same AutoNetSubspec `__LineN` prefix and
releases that complete line in one query while retaining every other line. Both
forms add the corresponding field bounds and construct the branch-local formula

```text
forall failure,destination .
  (branch_guard and at_most_k and destination_domain)
  => exists device_state . seed_without_original_target_pins
```

Only the released field or line remains free. Quantifier elimination produces
one field-level
subspecification for each `(branch, h)` pair and one line-level subspecification
for each `(branch, line)` pair. Existing AutoNetSubspec simplification and
normalization may propose a smaller formula, but the result is accepted only if
an independent disagreement query is `UNSAT`. Remaining non-target variables,
missing fixed configuration pins, timeout, `UNKNOWN`, or an imprecise goal fail
closed. Stage 3 performs neither per-scenario merging nor cross-branch
intersection; stage 4 performs that intersection separately.

After the global stage-2 gate passes, stage 3 may project independent
`(router, branch)` seeds concurrently. Each worker is read-only with respect to
the consistency artifacts and uses a private temporary normalization directory.
Only the main process writes `3_branch_subspecs/`, preserving the source report's
branch order and deterministic provenance. Any worker error makes the complete
stage fail closed.

As in the concrete pipeline, an IP/mask pair is one field target: both pins are
released together, the result is stored under the `__ip` name, and a duplicate
standalone `__mask` entry is not emitted. Stage 3 reuses
`save_synthesis_metadata`, `normalize_subspec`,
`save_field_level_subspecs`, and `save_line_level_subspecs` from AutoNetSubspec.
It also reuses the concrete configuration bounds, SMT syntax utilities, and
IP/mask pairing rule. It does not use the concrete impact check, concrete
complete-forward/reverse files, concrete goal extraction, or a concrete
subspecification candidate. The complete reuse audit is in
`docs/SYMBOLIC_SUBSPEC_REUSE_AUDIT.md`.

The root contains a concise summary and complete structured result. Each checked
router has AutoNetSubspec-style field and line reports; `[from r4-r2-r1]`
identifies the symbolic branch that produced an entry:

```text
3_branch_subspecs/
  branch_subspecs.txt
  branch_subspecs.json
  r1/
    field_level_subspecs.txt
    line_level_subspecs.txt
    branch_subspecs.json
  r2/
    field_level_subspecs.txt
    line_level_subspecs.txt
    branch_subspecs.json
```

The root text report contains compact branch coverage. Router field/line reports
use the original `Config Variable` / `Line Group` / `Subspecs (N)` presentation.
The JSON reports preserve every branch, field, line, guard, complete constraint,
derivation kind, and solver time. Schema version 5 adds `branch_provenance` and
`constraint_provenance`: each formula atom maps to the symbolic branch scenario
sets that produced it, while each scenario set retains both the readable route
guard and exact encoded `LINK-UP-*` guard/failure budget. The seed SHA-256 makes
the derivation input auditable. Each projection also lists the checked
symbolic-RIB attribute observations released because they depend on its target
configuration field. A concrete failure witness can be solved on
demand from these formulas; assignments are not enumerated eagerly.

## 10. Final intersection stage

Stage 4 is invoked after stage 3:

```text
4_branch_intersection.py <symbolic_output_dir>
```

For each field target `h`, it constructs:

```text
FinalField(h) = and BranchField(b, h)
                    for every branch b in which h occurs
```

The same operation is applied independently to every line target. A branch in
whose device slice the target does not occur contributes `true`; it is not a
missing result. This stage does not release multiple unrelated fields together,
so field-level outputs retain the established one-target-at-a-time semantics.

The input must be a complete PASS schema-v5 stage-3 report. Every referenced seed
is checked against its recorded SHA-256. Each simplified final formula must be
target-only, satisfiable, and exactly equivalent to the unsimplified conjunction;
the disagreement query must be `UNSAT`. Integer output keeps a configured
comparison threshold when possible, such as `< 200` rather than the solver's
discrete predecessor `<= 199`.

```text
4_final_subspecs/
  final_subspecs.txt
  final_subspecs.json
  r1/
    field_level_subspecs.txt
    line_level_subspecs.txt
```

The JSON stores each contributing branch-local formula. Every final atom records
the branch provenance IDs and source constraint IDs that entail it, so a bound
such as `R1 local-pref < 200` remains traceable to its symbolic route guard.
All routers in the checked scope remain visible in the text report and output
tree. Intersection is keyed by `(config_owner, target)`, where `config_owner`
is parsed from `Config_<owner>_*`. The verification router remains in each
source record as provenance. Consequently, obligations over the same
`Config_r1_*` target arising from R2 and R3 branches are intersected into R1's
configuration result. A router with no owned target is reported explicitly
with empty field- and line-level outputs.

## 11. Implementation order

1. Keep negative coverage for wrong attributes, peer/interface mappings,
   malformed local-origin provenance, missing variables, and over-budget guards.
2. Preserve the all-branches consistency gate when connecting this stage to the
   subspecification pipeline.
3. Only after the global gate passes, release `h` and derive branch-local
   subspecifications.
4. Intersect branch-local subspecifications only after their field semantics
   and branch coverage have been audited; prove the simplified final formula
   equivalent before writing it.
