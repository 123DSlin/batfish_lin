# SpecLens prefix field alignment

The upstream reference is `declarative-systems-lab/batfish`, branch `speclens`:

- `speclens/4_subspec_simplifier.py`, `_compute_subspec_field_level_pair_from_line_level`: keep IP/mask free together and restore original sibling equalities in the line goal.
- The same file's `_compute_subspec_field_level_from_line_level` restores every non-target field equality for ordinary fields.
- `speclens/utils/util_subspec.py`, `_write_compute_smt2_field_level_pair`: the alternative direct concrete-baseline pair computation.

The symbolic implementation now computes branch line projections first and structurally substitutes non-target configuration constants into each applicable line result. The existing IP/mask pair identity is unchanged. There are no new mask/length or source-command legality constraints.

This adapts the upstream line-specialization algorithm rather than replacing the symbolic solver with concrete encoding simplification. Symbolic failures remain universal under the branch guard and budget; state remains existential. Line and field targets can release different route observations. A specialized candidate is accepted only after an UNSAT disagreement check against the complete field projection. Failed equivalence falls back to the existing direct symbolic projection. The normalizer's result is checked again. Disappearing variables are never restored to their original values as an unproved fallback.

Accepted specializations record `method=symbolic-line-specialization`, the parent line formula/group, both joint target symbols, and fixed sibling symbols. Other existing derivation methods remain valid for unrestricted domains and direct projections.

Direct projections and line specializations share `_SmtDocument.fixed_config_values` for sibling substitution. A parent line must contain the full field target and be free of model symbols outside its declared line coordinates before specialization. Ordinary-field provenance references the ordinary upstream function; joint IP/mask provenance references the pair function.

`runs/stage3_compatibility_20261214/validate.py` bootstraps its inputs from the recorded Q2 fixture, exercises serial API and parallel CLI output, compares their contracts with the prior version, reads legacy text reports and runs the existing Stage4 consumer. `validation.json` records the results. The focused suite includes non-host destinations, universal failures, Boolean fields, malformed parents, UNKNOWN equivalence, consistency-gate rejection and the earlier pair/fallback cases.

Before changes, snapshot commit `16a9fc83ee` was pushed to the existing `feature/yu-symbolic-route` branch of `123DSlin/batfish_lin`. The independent working directory is `auto_traffic_symbolic`; its versioned snapshot lives at `batfish/tools/auto_traffic_symbolic`.

Q2 validation is under `runs/q2_github_fields_20261214`. Unit tests explicitly reject an overly strict original-IP/mask candidate, reject an overly broad candidate, exercise direct fallback, and check all 33 canonical covering CIDRs. The full-seed audit checks all 14 pair projections and 66 covering witnesses at X/S. Existing baseline contracts are kept under `runs/q2_encoded_fields_20261214` for comparison.
