# Symbolic subspecification reuse audit

## Decision

The concrete AutoNetSubspec implementation is reused only for
configuration-domain knowledge, syntax handling, post-projection normalization,
and presentation. It is not used to generate a subspecification candidate from
a branch seed and is not the semantic solver for a symbolic branch.

For a target configuration field or line `h`, the symbolic result is the exact
projection

```text
forall failure,destination .
  (branch_guard and at_most_k and destination_domain)
  => exists device_state . seed_without_original_h_pin
```

Only `h` remains free. Every returned projection is checked for equivalence to
this formula. An `UNSAT` disagreement query is required; timeout, `UNKNOWN`, a
remaining non-target symbol, or missing non-target configuration pin fails the
branch calculation closed.

## Reused unchanged

| Concrete component | Symbolic use |
| --- | --- |
| `utils.util_smt` S-expression parser/serializer | Parse seeds and generated goals without regex-based SMT rewriting. |
| `get_bounds_for_multiple_config_variables` | Apply exactly the same legal domains for Boolean, integer, prefix, local-preference, MED, and other configuration fields. |
| `is_ip_mask_pair` | Keep the concrete convention that an IP/mask pair is one field target. |
| `subspec_string_to_list` / `subspec_string_to_smt2_and` | Preserve the existing textual formula interchange format. |
| `save_synthesis_metadata` / `find_metadata_file` | Feed an already projected target-only formula into the existing metadata-driven normalizer. |
| `save_field_level_subspecs` / `save_line_level_subspecs` | Keep the established router/field/line-readable output format. |

These utilities do not decide symbolic quantifier semantics, so direct reuse is
safe.

## Reused behind a proof boundary

| Shared component | Restriction in symbolic mode |
| --- | --- |
| `normalize_subspec` | Applied only after symbolic projection. Its output is independently equivalence-checked. If normalization changes the target solution set, the exact pre-normalized projection is retained. |
| Generic formula writers and parsers | Used after symbolic projection and never as a substitute for symbolic route semantics. |

This boundary is necessary because the concrete seed simplifier, including
`solve-eqs`, preserves satisfiability but not necessarily the solution set of a
free target variable. Symbolic stage 3 never runs that simplifier. Its own
quantifier-elimination output and optional post-normalization result are both
checked against the complete symbolic formula.

## Symbolic-specific implementation

The following logic must not be taken from the concrete pipeline:

- parsing and retaining named `selection_guard` and `at_most_k` assertions;
- partitioning free target fields, universal failure/destination variables, and
  existential Minesweeper/device state;
- building the guarded quantified projection without enumerating failures;
- staged quantified elimination, exact De Morgan canonicalization, and exact
  destination-prefix containment;
- residual-symbol auditing and bidirectional equivalence checking;
- fail-closed handling of missing pins, timeout, `UNKNOWN`, and imprecise goals;
- branch/scenario provenance and stable constraint identifiers.

The small field/line target adapter in `3_branch_simplifier.py` mirrors the
concrete grouping convention but is intentionally independent of
`SubspecSimplifier`: that class discovers targets from concrete
`complete_reverse_*` files and carries concrete impact-check state. Importing it
would couple symbolic stage 3 to the concrete pipeline and mutate the preserved
concrete execution path.

## Deliberately not reused

- `check_impact_forward` and the concrete `complete_forward_*` /
  `complete_reverse_*` workflow: symbolic stage 3 must process every consistency-
  gated branch directly.
- The concrete "no extracted goal means use the original equality" rule as a
  correctness fallback: symbolic mode requires a proof, not a conservative-
  looking guess.
- Per-device occurrence aggregation: provenance is per symbolic route branch,
  not merely `[from device]`.
- Failure-assignment loops: one branch guard denotes the complete symbolic
  scenario set.
- Concrete goal extraction and concrete candidate generation: every stage-3
  formula originates from the symbolic branch seed and its quantified
  projection.

## Provenance contract

`branch_subspecs.json` schema version 5 records two linked indexes:

- `branch_provenance`: the route guard, exact encoded `LINK-UP-*` guard, exact
  at-most-`k` expression, failure variables, seed path and SHA-256, router,
  destination, protocol, and selected peer;
- `constraint_provenance`: one stable ID per normalized field/line atom, plus
  all branch provenance IDs and projection methods that produced it.

Each field/line projection also records
`released_route_attribute_bindings`. These are concrete symbolic-RIB attribute
observations retained by the stage-2 consistency check but removed from that
specific stage-3 projection because the Minesweeper equations establish a
value-flow dependency from the released configuration field.

The readable files retain compact `[from <branch>]` labels. The JSON is the
authoritative audit record. Stage 4 propagates those provenance IDs when it
intersects, simplifies, or deduplicates constraints. For debugging, a concrete
failure witness can be generated on demand by solving the recorded encoded
guard together with its at-most-`k` expression; failure assignments are not
pre-enumerated or stored.

## Stage-4 intersection proof boundary

`4_branch_intersection.py` reuses the stage-3 S-expression parser, exact
equivalence checker, target-only residual-symbol audit, field/line writers, and
integer interval representation. It does not rerun concrete candidate
generation or symbolic branch projection. Its semantic input is exactly:

```text
Final(owner, target) = conjunction of Branch(router, branch, target)
                       for every symbolic branch containing that owned target
```

Here `owner` is parsed from the `Config_<owner>_*` target. The verification
router remains attached to every source branch as provenance, but final files
are grouped by configuration owner, matching AutoNetSubspec's per-device
configuration-location semantics. Thus R2/R3 obligations over a
`Config_r1_*` field are intersected into R1's result rather than emitted as R2
or R3 configuration.

The final candidate is written only when a disagreement check proves it exactly
equivalent to that conjunction and a separate SAT check confirms that a witness
exists. The source report SHA-256 and every seed SHA-256 are checked. The final
JSON stores each unsimplified branch formula and maps every readable final atom
back to the branch and source constraint IDs that entail it.
