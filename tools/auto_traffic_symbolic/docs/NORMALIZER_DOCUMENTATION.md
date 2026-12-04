# Normalizer Documentation

This document describes the normalization rules and control logic for `normalizer1` and `normalizer2` in `utils/subspec_normalization_rules.py`.

## Overview

The normalization process consists of two stages:

1. **normalizer1**: Applied iteratively with Z3 simplification
   - Expands let expressions
   - Normalizes comparison operators
   - Eliminates redundant constraints using `target_dst_ip`

2. **normalizer2**: Applied once after normalizer1 iterations converge
   - Reorders comparison constraints
   - Eliminates redundant comparison constraints
   - Applies De Morgan's laws to bitwise and logical operations

---

## normalizer1

### Function Signature

```python
def normalizer1(subspec: str, target_dst_ip: Optional[str] = None) -> str
```

### Parameters

- **`subspec`** (`str`): Subspec string to normalize
  - Supports SMT `(and ...)` format or `" AND "` separated format

- **`target_dst_ip`** (`Optional[str]`): Target IP/mask string (e.g., `"192.0.2.0/24"`)
  - Used to construct target dst-ip constraint for simplifying other dst-ip extract constraints
  - Default: `None`

### Rules (Applied in Order)

#### Rule 1: LetExpressionExpansionRule

**Purpose**: Expand `(let ((var expr)) body)` expressions by replacing `var` with `expr` in `body`.

**Transformations**:
- `(let ((a!1 expr)) body)` → `body` with all occurrences of `a!1` replaced by `expr`

**Features**:
- Handles nested let expressions (from innermost to outermost)
- Uses topological sort to handle dependencies
- Prevents variable capture using word boundary matching
- Has size limits to prevent exponential blow-up

**Example**:
```
Input:  (let ((a!1 (= Config_var true))) (and a!1 (or a!1 false)))
Output: (and (= Config_var true) (or (= Config_var true) false))
```

---

#### Rule 2: ComparisonOperatorNormalizationRule

**Purpose**: Normalize comparison operators to have variables on the left and constants on the right.

**Transformations**:
- `(>= constant variable)` → `(<= variable constant)`
- `(<= constant variable)` → `(>= variable constant)`
- `(> constant variable)` → `(< variable constant)`
- `(< constant variable)` → `(> variable constant)`

**Example**:
```
Input:  (>= 5 Config_value) AND (< 10 |0_dst-ip|)
Output: (<= Config_value 5) AND (> |0_dst-ip| 10)
```

---

#### Rule 3: ConstraintRedundancyEliminationRule

**Purpose**: Use `target_dst_ip` (hard constraint) to simplify extract constraints on `|0_dst-ip|`.

**Context**: 
- **CRITICAL**: Assumes `target_dst_ip` is a **hard constraint** that must always be satisfied.

**Logic** (6 cases):

1. **Compatible, shorter prefix**: Simplify to `true`
   - Example: Target = `198.51.100.0/24`, Other = `198.51.0.0/16` → `true`

2. **Contradictory, shorter prefix**: Simplify to `false`
   - Example: Target = `198.51.100.0/24`, Other = `192.0.2.0/16` → `false`

3. **Same length, different values**: Simplify to `false`
   - Example: Target = `198.51.100.0/24`, Other = `192.0.2.0/24` → `false`

4. **Same length, same values**: Keep unchanged
   - Example: Target = `198.51.100.0/24`, Other = `198.51.100.0/24` → unchanged

5. **Contradictory, longer prefix**: Simplify to `false`
   - Example: Target = `198.51.100.0/24`, Other = `198.51.120.0/25` → `false`
   - Comparison: Extract first 24 bits of Other vs Target (don't match)

6. **Compatible, longer prefix**: Keep unchanged
   - Example: Target = `198.51.100.0/24`, Other = `198.51.100.128/25` → unchanged
   - Comparison: Extract first 24 bits of Other vs Target (match, but more specific)

**Implementation**:
- Constructs target constraint from `target_dst_ip` (hex format for 4-bit aligned, binary otherwise)
- Uses bitwise operations to extract and compare prefix bits
- Handles negation correctly: `(not constraint)` → opposite value

---

## normalizer2

### Function Signature

```python
def normalizer2(subspec: str) -> str
```

### Rules (Applied in Order)

#### Rule 0: ComparisonConstraintReorderingRule

**Purpose**: Reorder comparison constraints for readability.

**Transformation**:
- For the same variable: `>=` / `>` constraints first, then `<=` / `<` constraints
- Groups by variable name, then sorts by operator priority

**Example**:
```
Input:  (<= Config_XXX 32) AND (>= Config_XXX 24)
Output: (>= Config_XXX 24) AND (<= Config_XXX 32)
```

**Soundness**: ✅ **SOUND** - Reordering `AND` operands does not change semantics (commutativity of AND).

---

#### Rule 1: RedundantComparisonEliminationRule

**Purpose**: Eliminate redundant comparison constraints on the same variable.

**Transformations**:
- `(>= X 0) AND (>= X 24)` → `(>= X 24)` (keep larger value)
- `(<= X 32) AND (<= X 24)` → `(<= X 24)` (keep smaller value)
- `(> X 0) AND (> X 24)` → `(> X 24)` (keep larger value)
- `(< X 32) AND (< X 24)` → `(< X 24)` (keep smaller value)

**Soundness**: ✅ **SOUND** - If `X >= 24`, then `X >= 0` is automatically true (redundant).

---

#### Rule 2: BitwiseDeMorganRule

**Purpose**: Apply De Morgan's law to bitwise operations.

**Transformation**:
- `(bvnot (bvor (bvnot A) (bvnot B)))` → `(bvand A B)`

**Soundness**: ✅ **SOUND** - De Morgan's law for bitwise operations:
- `NOT (A OR B)` = `(NOT A) AND (NOT B)` in bitwise logic

**Limitation**: Only handles exactly 2 arguments in `bvor`.

---

#### Rule 3: LogicalDeMorganRule

**Purpose**: Apply De Morgan's law to logical operations.

**Sub-rules** (applied iteratively):

##### Sub-rule 1: Double Negation Elimination
```
(not (not X)) → X
```

##### Sub-rule 2: NOT(OR) → AND(NOT)
```
(not (or A B C)) → (and (not A) (not B) (not C))
```

##### Sub-rule 3: Universal OR → NOT(AND) Conversion ⭐
```
(or ...) → (not (and ...))  (only if at least one argument is (not ...))
```

**Conversion Logic**:
- **Condition**: Only applies if at least one argument in `(or ...)` is `(not ...)`
- For each argument:
  - If it's `(not X)`, add `X` to `(and ...)`
  - If it's not `(not ...)`, add `(not X)` to `(and ...)`
- **Exception**: If ALL arguments are NOT `(not ...)`, keep `(or ...)` unchanged

**Examples**:
- `(or (not A) (not B))` → `(not (and A B))` ✅
- `(or A (not B))` → `(not (and (not A) B))` ✅
- `(or (not A) B)` → `(not (and A (not B)))` ✅
- `(or (not A) (not B) C)` → `(not (and A B (not C)))` ✅
- `(or (not A) B (not C) D)` → `(not (and A (not B) C (not D)))` ✅
- `(or A B)` → `(or A B)` (unchanged) ⚠️

**Soundness**: ✅ **SOUND** - Standard De Morgan's laws:
- General formula: `(OR args...)` = `NOT (AND converted_args...)`
- Where `converted_args` are: `(not X)` → `X`, `X` → `(not X)`

**Implementation**:
- **Unified approach**: One rule handles all `(or ...)` cases with `(not ...)` arguments
- **Conditional conversion**: Only converts if at least one argument is `(not ...)`
- **Iterative application**: Rules applied iteratively until no changes (max 10 iterations)

---

## Summary

| Normalizer | Rule # | Rule Name | Purpose | Soundness |
|------------|--------|-----------|---------|-----------|
| **normalizer1** | 1 | LetExpressionExpansionRule | Expand let expressions | ✅ SOUND |
| **normalizer1** | 2 | ComparisonOperatorNormalizationRule | Normalize comparison operators | ✅ SOUND |
| **normalizer1** | 3 | ConstraintRedundancyEliminationRule | Eliminate redundant constraints using `target_dst_ip` | ✅ SOUND |
| **normalizer2** | 0 | ComparisonConstraintReorderingRule | Reorder comparison constraints | ✅ SOUND |
| **normalizer2** | 1 | RedundantComparisonEliminationRule | Eliminate redundant comparison constraints | ✅ SOUND |
| **normalizer2** | 2 | BitwiseDeMorganRule | Apply De Morgan's law to bitwise operations | ✅ SOUND |
| **normalizer2** | 3 | LogicalDeMorganRule | Apply De Morgan's law to logical operations | ✅ SOUND |

## Overall Verdict

✅ **ALL RULES ARE SOUND** - All normalization rules preserve the semantic meaning of subspecs.

---

## Usage in Pipeline

In `5_subspec_normalizer.py`, the normalization process works as follows:

1. **Iterative Loop** (steps 2-7):
   - Apply `normalizer1` to current subspec
   - Convert to SMT2 format
   - Call Z3 for simplification
   - Extract Config-related constraints
   - Repeat until subspec no longer changes

2. **Final Normalization** (step 9):
   - Apply `normalizer1` again (to expand any let expressions that Z3 may have reintroduced)
   - Apply `normalizer2` (to apply final formatting rules)
   - Write to normalized output file

---

## Notes

- **Order matters**: Rules are applied in fixed order
- **Let expansion first**: Must expand let expressions before other rules can work correctly
- **Target Dst-IP**: `target_dst_ip` is a hard constraint (强制约束) - must always be satisfied
- **Iterative application**: Some rules (especially LogicalDeMorganRule) may require multiple iterations
- **Soundness**: All transformations preserve semantic equivalence

