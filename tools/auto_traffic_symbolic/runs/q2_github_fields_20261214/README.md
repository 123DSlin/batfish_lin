# Q2 GitHub field-processing alignment

Baseline was pushed first as commit `16a9fc83ee` on the existing `123DSlin/batfish_lin` branch `feature/yu-symbolic-route`. No branch was created. The working implementation is `auto_traffic_symbolic/3_branch_simplifier.py`; the repository copy is `tools/auto_traffic_symbolic`.

This run uses the same raw SMT/configs and Stage1/2 seeds as `../q2_encoded_fields_20261214/work`. Stage3 now computes line results first and fixes sibling configuration constants before jointly specializing IP/mask. It follows SpecLens's line-to-field workflow while retaining the full symbolic equivalence check and direct projection fallback. No mask/length binding or CIDR command compiler was added.

Validation:

- Stage3/4 PASS; forwarding export succeeded for all three paths.
- 11 branches, 137 field projections, 52 line projections; final 29 fields / 14 lines.
- Field methods: 36 line specializations, 99 domain equivalences, 2 direct staged projections.
- `compare_baseline.py`: 232 original/new branch and final contracts equivalent; two differ only in text.
- `audit_prefix_algorithm.py`: all 14 full-seed pair checks pass and all 66 canonical covering-prefix witnesses are accepted.
- `targeted_tests.log`: 33 tests pass, including 8 new tests for pair coverage, strict/broad candidate rejection, direct fallback, fixed ge siblings and error isolation.
- `baseline_branch_tests.log` and `branch_tests_after_fallback.log`: both the pre-change snapshot and final implementation have the same 2 failures in the 13-test historical fixture suite. Historical fixture tests are not claimed as passing. The initial post-change attempt is kept separately.

To rerun from this project's directory:

```sh
python3 3_branch_simplifier.py runs/q2_github_fields_20261214/work --workers 4 --timeout 180
python3 4_branch_intersection.py runs/q2_github_fields_20261214/work
python3 runs/q2_github_fields_20261214/compare_baseline.py
python3 runs/q2_github_fields_20261214/audit_prefix_algorithm.py
```

No Userstudy input or frontend was changed in this alignment step.
