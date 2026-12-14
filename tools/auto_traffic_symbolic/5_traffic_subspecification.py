#!/usr/bin/env python3
"""Project symbolic traffic loads to exact configuration-field subspecifications.

The traffic encoder already embeds the control-plane branches in each symbolic
load expression.  This stage therefore projects failures per capacity property
and intersects the resulting link-local constraints.  It does not enumerate
route branches or failure assignments.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
from typing import Any, Optional

from utils.util_smt import (
    parse_smt2_sexpr,
    serialize_smt2_sexpr,
    subspec_string_to_smt2_and,
    tokenize_smt2_sexpr,
)
from utils.util_symbolic import (
    ConfigPin,
    SmtDocument,
    SmtSolver,
    SubspecificationError,
    and_expression,
    collect_declared_symbols,
    residual_declared_symbols,
    serialize_subspec_expression,
    substitute_symbols,
)


class TrafficSubspecificationError(RuntimeError):
    """Raised when traffic projection cannot be established exactly."""


@dataclass(frozen=True)
class LinkProjection:
    load_variable: str
    capacity_assertion: str
    constraint: str
    solver_seconds: float
    equivalence_check: str = "UNSAT"


@dataclass(frozen=True)
class WeightSubspecification:
    target_weights: tuple[str, ...]
    original_values: dict[str, str]
    constraint: str
    link_projections: tuple[LinkProjection, ...]
    universal_failure_variables: tuple[str, ...]
    non_target_weights_pinned: tuple[str, ...]
    equivalence_check: str = "UNSAT"

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["target_weights"] = list(self.target_weights)
        result["link_projections"] = [asdict(item) for item in self.link_projections]
        result["universal_failure_variables"] = list(
            self.universal_failure_variables
        )
        result["non_target_weights_pinned"] = list(self.non_target_weights_pinned)
        return result


@dataclass(frozen=True)
class TrafficSubspecificationReport:
    generated_at: str
    source_smt: str
    source_sha256: str
    failure_semantics: str
    weight_domain: str
    joint: WeightSubspecification
    localized: tuple[WeightSubspecification, ...]
    schema_name: str = "tolerance-symbolic-traffic-subspec-report"
    schema_version: int = 1
    status: str = "PASS"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_name": self.schema_name,
            "schema_version": self.schema_version,
            "status": self.status,
            "generated_at": self.generated_at,
            "source_smt": self.source_smt,
            "source_sha256": self.source_sha256,
            "failure_semantics": self.failure_semantics,
            "weight_domain": self.weight_domain,
            "intersection_semantics": (
                "conjunction-of-universally-safe-link-capacity-projections"
            ),
            "joint": self.joint.to_dict(),
            "localized": [item.to_dict() for item in self.localized],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2) + "\n"

    def to_text(self) -> str:
        output = [
            "=" * 80,
            "SYMBOLIC TRAFFIC-ENGINEERING SUBSPECIFICATION",
            "=" * 80,
            "",
            f"Overall status: {self.status}",
            f"Source: {self.source_smt}",
            "Semantics: all encoded links remain below capacity for every failure",
            "assignment admitted by the encoded failure budget.",
            "",
            "Joint exact configuration region:",
            f"  Targets: {', '.join(self.joint.target_weights)}",
            f"  Constraint: {self.joint.constraint}",
            f"  Equivalence check: {self.joint.equivalence_check}",
            "",
            "Localized one-field slices (all other fields pinned):",
        ]
        for item in self.localized:
            output.extend(
                [
                    f"  {item.target_weights[0]}:",
                    f"    {item.constraint}",
                    f"    equivalence: {item.equivalence_check}",
                ]
            )
        return "\n".join(output) + "\n"


@dataclass(frozen=True)
class _TrafficEncoding:
    document: SmtDocument
    weights: tuple[ConfigPin, ...]
    failure_variables: tuple[str, ...]
    failure_budget: object
    weight_domains: dict[str, tuple[object, ...]]
    load_definitions: dict[str, object]
    capacities: tuple[tuple[str, object], ...]


class TrafficSubspecificationEngine:
    """Derive joint and localized exact constraints over traffic-affecting Config_* fields."""

    _SMT_FILE = "smt_traffic_encoding.smt2"
    _OUTPUT_DIRECTORY = "5_traffic_subspecs"

    def __init__(
        self,
        work_directory: Path | str,
        *,
        z3_path: Optional[Path | str] = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.work_directory = Path(work_directory).resolve()
        self.source_path = self.work_directory / self._SMT_FILE
        self.solver = SmtSolver(z3_path=z3_path, timeout_seconds=timeout_seconds)

    def run(
        self,
        *,
        targets: Optional[tuple[str, ...]] = None,
        output_directory: Optional[Path | str] = None,
    ) -> TrafficSubspecificationReport:
        if not self.source_path.is_file():
            raise TrafficSubspecificationError(
                f"missing traffic SMT encoding: {self.source_path}"
            )
        source_bytes = self.source_path.read_bytes()
        encoding = self._parse(source_bytes.decode("utf-8"))
        available = tuple(pin.name for pin in encoding.weights)
        selected = available if targets is None else tuple(dict.fromkeys(targets))
        unknown = sorted(set(selected) - set(available))
        if unknown:
            raise TrafficSubspecificationError(
                "unknown traffic configuration target(s): " + ", ".join(unknown)
            )
        if not selected:
            raise TrafficSubspecificationError(
                "traffic encoding contains no selected Config_* targets"
            )

        joint = self._derive(encoding, frozenset(selected))
        localized = tuple(
            self._derive(encoding, frozenset((target,))) for target in selected
        )
        report = TrafficSubspecificationReport(
            generated_at=datetime.now(timezone.utc).isoformat(),
            source_smt=str(self.source_path),
            source_sha256=hashlib.sha256(source_bytes).hexdigest(),
            failure_semantics="universal-within-encoded-at-most-k-budget",
            weight_domain="positive-uint32",
            joint=joint,
            localized=localized,
        )
        output = (
            Path(output_directory).resolve()
            if output_directory is not None
            else self.work_directory / self._OUTPUT_DIRECTORY
        )
        self._write_report(output, report, encoding.document)
        return report

    def _derive(
        self, encoding: _TrafficEncoding, target_names: frozenset[str]
    ) -> WeightSubspecification:
        document = encoding.document
        replacements = {
            pin.name: parse_smt2_sexpr(tokenize_smt2_sexpr(pin.original_value))
            for pin in encoding.weights
            if pin.name not in target_names
        }
        target_pins = tuple(
            pin for pin in encoding.weights if pin.name in target_names
        )
        domain = and_expression(
            substitute_symbols(expression, replacements)
            for name in sorted(target_names)
            for expression in encoding.weight_domains[name]
        )

        expected_links: list[object] = []
        projected_links: list[object] = []
        reports: list[LinkProjection] = []
        for load_name, capacity in encoding.capacities:
            load_expression = substitute_symbols(
                encoding.load_definitions[load_name], replacements
            )
            capacity_expression = substitute_symbols(
                substitute_symbols(capacity, {load_name: load_expression}),
                replacements,
            )
            robust: object = [
                "=>",
                encoding.failure_budget,
                capacity_expression,
            ]
            if encoding.failure_variables:
                robust = [
                    "forall",
                    document.quantifier_bindings(list(encoding.failure_variables)),
                    robust,
                ]
            expected_links.append(robust)
            started = time.monotonic()
            projected = self.solver.project(
                document,
                target_pins,
                robust,
                f"traffic projection for {load_name}",
            )
            elapsed = time.monotonic() - started
            residual = residual_declared_symbols(
                projected, document.declarations, target_names
            )
            if residual:
                raise TrafficSubspecificationError(
                    f"traffic projection for {load_name} retained symbols: "
                    + ", ".join(residual)
                )
            equivalent, _ = self.solver.equivalent(document, robust, projected)
            if not equivalent:
                raise TrafficSubspecificationError(
                    f"traffic projection for {load_name} failed equivalence check"
                )
            projected_expression = parse_smt2_sexpr(
                tokenize_smt2_sexpr(subspec_string_to_smt2_and(projected) or "true")
            )
            projected_links.append(projected_expression)
            reports.append(
                LinkProjection(
                    load_variable=load_name,
                    capacity_assertion=serialize_smt2_sexpr(capacity_expression),
                    constraint=projected,
                    solver_seconds=elapsed,
                )
            )

        expected = _clean_and((domain, *expected_links))
        candidate_expression = _clean_and((domain, *projected_links))
        constraint = serialize_subspec_expression(candidate_expression)
        equivalent, _ = self.solver.equivalent(document, expected, constraint)
        if not equivalent:
            raise TrafficSubspecificationError(
                "intersected traffic subspecification failed equivalence check"
            )
        residual = residual_declared_symbols(
            constraint, document.declarations, target_names
        )
        if residual:
            raise TrafficSubspecificationError(
                "intersected traffic subspecification retained symbols: "
                + ", ".join(residual)
            )
        return WeightSubspecification(
            target_weights=tuple(sorted(target_names)),
            original_values={pin.name: pin.original_value for pin in target_pins},
            constraint=constraint,
            link_projections=tuple(reports),
            universal_failure_variables=encoding.failure_variables,
            non_target_weights_pinned=tuple(sorted(replacements)),
        )

    @staticmethod
    def _parse(text: str) -> _TrafficEncoding:
        document = SmtDocument.parse(text)
        # Every Config_* pin referenced by the traffic formula is a valid projection target.
        # This includes SR candidate weights and IS-IS interface costs.
        weights = tuple(document.config_pins)
        weight_names = frozenset(pin.name for pin in weights)
        bool_names = frozenset(
            name for name, sort in document.declarations.items() if sort == "Bool"
        )
        load_names = frozenset(
            name for name, sort in document.declarations.items()
            if name.startswith("load_") and sort == "Real"
        )
        pin_indices = frozenset(pin.assertion_index for pin in weights)
        domains: dict[str, list[object]] = {name: [] for name in weight_names}
        load_definitions: dict[str, object] = {}
        capacities: list[tuple[str, object]] = []
        budgets: list[object] = []
        unclassified: list[str] = []

        for index, assertion in enumerate(document.assertions):
            if index in pin_indices:
                continue
            symbols = collect_declared_symbols(assertion, document.declarations)
            assertion_loads = symbols.intersection(load_names)
            assertion_weights = symbols.intersection(weight_names)
            assertion_bools = symbols.intersection(bool_names)
            definition = TrafficSubspecificationEngine._load_definition(
                assertion, load_names
            )
            if definition is not None:
                name, expression = definition
                if name in load_definitions:
                    raise TrafficSubspecificationError(
                        f"load variable {name} has multiple definitions"
                    )
                load_definitions[name] = expression
            elif assertion_loads:
                if len(assertion_loads) != 1 or not TrafficSubspecificationEngine._is_capacity_assertion(
                    assertion, next(iter(assertion_loads))
                ):
                    unclassified.append(serialize_smt2_sexpr(assertion))
                else:
                    capacities.append((next(iter(assertion_loads)), assertion))
            elif assertion_weights and not assertion_bools:
                if len(assertion_weights) != 1:
                    unclassified.append(serialize_smt2_sexpr(assertion))
                else:
                    domains[next(iter(assertion_weights))].append(assertion)
            elif assertion_bools and not assertion_weights:
                budgets.append(assertion)
            elif assertion == "true":
                continue
            else:
                unclassified.append(serialize_smt2_sexpr(assertion))

        if unclassified:
            raise TrafficSubspecificationError(
                "unclassified traffic SMT assertion(s): " + "; ".join(unclassified)
            )
        missing = sorted(load_names - set(load_definitions))
        if missing:
            raise TrafficSubspecificationError(
                "load variables without definitions: " + ", ".join(missing)
            )
        if not capacities:
            raise TrafficSubspecificationError("traffic encoding has no capacity assertions")
        for load_name, _ in capacities:
            if load_name not in load_definitions:
                raise TrafficSubspecificationError(
                    f"capacity references undefined load variable {load_name}"
                )
        empty_domains = sorted(name for name, values in domains.items() if not values)
        if empty_domains:
            raise TrafficSubspecificationError(
                "configuration variables without domain constraints: "
                + ", ".join(empty_domains)
            )
        return _TrafficEncoding(
            document=document,
            weights=tuple(sorted(weights, key=lambda pin: pin.name)),
            failure_variables=tuple(sorted(bool_names)),
            failure_budget=and_expression(budgets),
            weight_domains={name: tuple(values) for name, values in domains.items()},
            load_definitions=load_definitions,
            capacities=tuple(capacities),
        )

    @staticmethod
    def _load_definition(
        assertion: object, load_names: frozenset[str]
    ) -> Optional[tuple[str, object]]:
        if not isinstance(assertion, list) or len(assertion) != 3 or assertion[0] != "=":
            return None
        left, right = assertion[1], assertion[2]
        if isinstance(left, str) and left in load_names:
            return left, right
        if isinstance(right, str) and right in load_names:
            return right, left
        return None

    @staticmethod
    def _is_capacity_assertion(assertion: object, load_name: str) -> bool:
        return (
            isinstance(assertion, list)
            and len(assertion) == 3
            and assertion[0] in {"<", "<=", ">", ">="}
            and (assertion[1] == load_name or assertion[2] == load_name)
        )

    @staticmethod
    def _write_report(
        output: Path,
        report: TrafficSubspecificationReport,
        document: SmtDocument,
    ) -> None:
        output.mkdir(parents=True, exist_ok=True)
        (output / "traffic_subspecs.json").write_text(
            report.to_json(), encoding="utf-8"
        )
        (output / "traffic_subspecs.txt").write_text(
            report.to_text(), encoding="utf-8"
        )
        constraint = subspec_string_to_smt2_and(report.joint.constraint) or "true"
        query = document.query(
            f"(assert {constraint})",
            "(check-sat)",
            ";(get-model)",
        )
        (output / "joint_weight_subspec.smt2").write_text(query, encoding="utf-8")


def _positive_float(raw: str) -> float:
    value = float(raw)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return value


def _clean_and(expressions: Any) -> object:
    """Build a conjunction without true operands or nested conjunctions."""

    values: list[object] = []
    for expression in expressions:
        if expression == "true":
            continue
        if isinstance(expression, list) and expression and expression[0] == "and":
            values.extend(item for item in expression[1:] if item != "true")
        else:
            values.append(expression)
    return and_expression(values)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Derive failure-aware traffic-engineering subspecifications from "
            "smt_traffic_encoding.smt2."
        )
    )
    parser.add_argument("work_directory", type=Path)
    parser.add_argument(
        "--target",
        action="append",
        dest="targets",
        help="Config_* field to release (repeatable; default: all fields)",
    )
    parser.add_argument("--z3", type=Path, help="optional Z3 executable")
    parser.add_argument(
        "--timeout",
        type=_positive_float,
        default=30.0,
        help="solver timeout per query in seconds (default: 30)",
    )
    parser.add_argument("--output", type=Path, help="optional output directory")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        report = TrafficSubspecificationEngine(
            args.work_directory,
            z3_path=args.z3,
            timeout_seconds=args.timeout,
        ).run(
            targets=None if args.targets is None else tuple(args.targets),
            output_directory=args.output,
        )
    except (OSError, SubspecificationError, TrafficSubspecificationError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Traffic subspecification status: {report.status}")
    print(f"Joint targets: {len(report.joint.target_weights)}")
    print(f"Joint constraint: {report.joint.constraint}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
