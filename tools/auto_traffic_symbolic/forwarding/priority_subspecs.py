"""Priority-ordered path and per-device configuration subspecifications.

Turns the strong route-preference preservation of symbolic subspecifications into
an operator-facing priority view:
  1. End-to-end paths are ranked (1, 2, 3, ...) according to the no-failure route
     selection priority starting at the source device (then subsequent hops).
  2. Each path reports its on-path forwarding intersection subspecification and
     every on-path device's route priority rank.
  3. Under each path's fault condition, every off-path device lists its
     compatible branches sorted by that device's own no-failure route priority
     (1, 2, 3, ...) along with each branch's Stage-3 subspecifications.
"""
from __future__ import annotations

from importlib import import_module
import ipaddress
import json
from pathlib import Path
from typing import Any

from forwarding.contracts import FaultContexts
from forwarding.output import safe_name
from forwarding.path_intersection import intersect_forwarding_branches
from utils.util_file import save_field_level_subspecs, save_line_level_subspecs

stage4 = import_module("4_branch_intersection")

_ORIGIN_TYPE_RANK = {
    "igp": 0,
    "egp": 1,
    "incomplete": 2,
}


def _ip_sort_value(raw: Any) -> int:
    if isinstance(raw, str) and raw:
        try:
            return int(ipaddress.ip_address(raw))
        except ValueError:
            pass
    return (1 << 128) - 1


def _as_path_length(raw: Any) -> int:
    if isinstance(raw, list):
        return len(raw)
    return 1 << 30


def route_preference_key(
    *,
    prefix: str,
    protocol: str,
    attributes: dict[str, Any],
) -> tuple[Any, ...]:
    """Return a comparison tuple (smaller = higher no-failure priority).

    Follows Batfish/Minesweeper's standard RIB + BGP best-path selection order:
      1. Longest prefix match (-prefixlen)
      2. Lowest administrative distance
      3. Protocol-specific comparison:
         - BGP: highest localPreference, shortest AS path, originType
           (igp < egp < incomplete), lowest MED (metric), lowest originatorIp
           (router-id), lowest receivedFromIp
         - Other protocols: lowest metric
    """
    prefix_len = ipaddress.ip_network(prefix, strict=False).prefixlen
    ad = attributes.get("administrativeCost")
    admin_dist = int(ad) if isinstance(ad, int) and not isinstance(ad, bool) else (1 << 30)
    proto = protocol.upper()
    if proto == "BGP":
        lp = attributes.get("localPreference")
        local_pref = int(lp) if isinstance(lp, int) and not isinstance(lp, bool) else 100
        as_len = _as_path_length(attributes.get("asPath"))
        origin_raw = str(attributes.get("originType") or "incomplete").lower()
        origin_rank = _ORIGIN_TYPE_RANK.get(origin_raw, 2)
        med_raw = attributes.get("metric")
        med = int(med_raw) if isinstance(med_raw, int) and not isinstance(med_raw, bool) else 0
        originator = _ip_sort_value(attributes.get("originatorIp"))
        received_from = _ip_sort_value(attributes.get("receivedFromIp"))
        return (
            -prefix_len,
            admin_dist,
            0,
            -local_pref,
            as_len,
            origin_rank,
            med,
            originator,
            received_from,
        )
    metric_raw = attributes.get("metric")
    metric = int(metric_raw) if isinstance(metric_raw, int) and not isinstance(metric_raw, bool) else 0
    return (-prefix_len, admin_dist, 1, metric, 0, 0, 0, 0, 0)


def preference_summary(
    *,
    prefix: str,
    protocol: str,
    attributes: dict[str, Any],
) -> dict[str, Any]:
    """Concise summary of the route attributes that determine no-failure priority."""
    summary: dict[str, Any] = {
        "prefix": prefix,
        "protocol": protocol,
        "administrative_distance": attributes.get("administrativeCost"),
    }
    if protocol.upper() == "BGP":
        as_path = attributes.get("asPath")
        summary.update(
            {
                "local_preference": attributes.get("localPreference", 100),
                "as_path_length": len(as_path) if isinstance(as_path, list) else None,
                "origin_type": attributes.get("originType"),
                "med": attributes.get("metric", 0),
                "originator_ip": attributes.get("originatorIp"),
                "received_from_ip": attributes.get("receivedFromIp"),
            }
        )
    else:
        summary["metric"] = attributes.get("metric", 0)
    return summary


def rank_device_branches(
    engine: Any,
    destination: str,
    vrf: str = "default",
) -> tuple[dict[str, list[dict[str, Any]]], dict[tuple[str, str], dict[str, Any]]]:
    """Rank every device's k-feasible MAIN branches by no-failure route priority.

    Returns:
      - device_priorities: {router: [ranked branch summary dicts]}
      - rank_index: {(router, candidate_id): {priority_rank, preference_key, ...}}
    """
    query = str(ipaddress.ip_network(destination, strict=False))
    routers = list(engine.report.get("scope", {}).get("routers", []))
    device_priorities: dict[str, list[dict[str, Any]]] = {}
    rank_index: dict[tuple[str, str], dict[str, Any]] = {}

    for router in routers:
        entries = engine.rib.forwarding_entries(
            router=router, vrf=vrf, destination=query
        )
        candidates: list[tuple[tuple[Any, ...], str, str, Any, dict[str, Any]]] = []
        for entry in entries:
            key = (router, vrf, query, entry.candidate_id)
            branch = engine.catalog.get(key)
            if branch is None:
                continue
            pref_key = route_preference_key(
                prefix=entry.prefix,
                protocol=entry.protocol,
                attributes=entry.attributes,
            )
            branch_name = branch.get("branch_name", Path(branch["seed_file"]).stem)
            candidates.append((pref_key, branch_name, entry.candidate_id, entry, branch))

        candidates.sort(key=lambda item: (item[0], item[1], item[2]))
        ranked: list[dict[str, Any]] = []
        prev_key: tuple[Any, ...] | None = None
        current_rank = 0
        total = len(candidates)
        for position, (pref_key, branch_name, candidate_id, entry, branch) in enumerate(
            candidates, 1
        ):
            if pref_key != prev_key:
                current_rank = position
                prev_key = pref_key
            summary = preference_summary(
                prefix=entry.prefix,
                protocol=entry.protocol,
                attributes=entry.attributes,
            )
            record = {
                "priority_rank": current_rank,
                "position": position,
                "total_device_branches": total,
                "router": router,
                "candidate_id": candidate_id,
                "branch_name": branch_name,
                "provenance_id": branch["provenance_id"],
                "selected_peer": entry.selected_peer,
                "selection_guard": str(entry.selection_guard.get("simplified", "")),
                "selection_guard_smt": branch["selection_guard_smt"],
                "seed_file": branch["seed_file"],
                "preference": summary,
            }
            ranked.append(record)
            rank_index[(router, candidate_id)] = {
                **record,
                "_preference_key": pref_key,
            }
        device_priorities[router] = ranked
    return device_priorities, rank_index


def _path_sort_key(
    path: dict[str, Any],
    rank_index: dict[tuple[str, str], dict[str, Any]],
) -> tuple[Any, ...]:
    """Lexicographic route-preference key along forwarding steps from source."""
    hop_keys = tuple(
        rank_index[(b["router"], b["candidate_id"])]["_preference_key"]
        for b in path["branches"]
    )
    return (hop_keys, len(path["path"]), tuple(path["path"]))


def _format_fault_summary(fault_context: dict[str, Any]) -> str:
    display = fault_context.get("display_condition", {})
    if display.get("kind") == "link_states_with_budget":
        parts = []
        failed = display.get("required_failed") or []
        up = display.get("required_up") or []
        if failed:
            parts.append("failed={" + ", ".join(failed) + "}")
        if up:
            parts.append("up={" + ", ".join(up) + "}")
        if not parts:
            parts.append("any within failure budget")
        if fault_context.get("includes_no_failure"):
            parts.append("includes_no_failure=True")
        return "; ".join(parts)
    return str(display.get("condition_smt") or fault_context.get("condition_smt"))


def _compact_branch_subspecs(branch: dict[str, Any]) -> dict[str, Any]:
    return {
        "fields": [
            {
                "config": item["config"],
                "released_configs": list(item.get("released_configs", [])),
                "original_value": item.get("original_value"),
                "constraint": item["constraint"],
                "unrestricted": item["unrestricted"],
                "derivation": item.get("derivation"),
            }
            for item in branch.get("fields", [])
        ],
        "lines": [
            {
                "line_group": item["line_group"],
                "configs": list(item.get("configs", [])),
                "constraint": item["constraint"],
                "unrestricted": item["unrestricted"],
                "derivation": item.get("derivation"),
            }
            for item in branch.get("lines", [])
        ],
    }


def build_priority_subspecs(
    work: Path | str,
    engine: Any,
    result: dict[str, Any],
    *,
    z3_path: Path | str | None = None,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Build priority-ordered path and per-device subspecifications."""
    work = Path(work).resolve()
    destination = result["destination"]
    vrf = result.get("vrf", "default")
    device_priorities, rank_index = rank_device_branches(engine, destination, vrf)

    stage4_engine = stage4.SymbolicIntersection(
        work, z3_path=z3_path, timeout_seconds=timeout_seconds
    )
    source_report, _ = stage4_engine._load_source_report()
    branch_index = {
        (b["router"], b["candidate_id"]): b for b in source_report["branches"]
    }
    faults = FaultContexts(engine)
    routers = list(engine.report.get("scope", {}).get("routers", []))

    sorted_paths = sorted(
        result["paths"],
        key=lambda path: _path_sort_key(path, rank_index),
    )

    ranked_paths: list[dict[str, Any]] = []
    prev_hop_keys: tuple[Any, ...] | None = None
    path_priority_rank = 0

    for position, path in enumerate(sorted_paths, 1):
        hop_keys = tuple(
            rank_index[(b["router"], b["candidate_id"])]["_preference_key"]
            for b in path["branches"]
        )
        if hop_keys != prev_hop_keys:
            path_priority_rank = position
            prev_hop_keys = hop_keys

        on_path_intersection = intersect_forwarding_branches(
            stage4_engine, path, branch_index, result
        )
        path_fault_context = faults.describe(path["condition_smt"])
        on_path_selected = {
            b["router"]: b for b in path["branches"]
        }
        on_path_devices = set(path["path"])
        network_contexts = path.get("network_device_contexts", {})

        on_path_steps: list[dict[str, Any]] = []
        for step_index, b in enumerate(path["branches"], 1):
            meta = rank_index[(b["router"], b["candidate_id"])]
            on_path_steps.append(
                {
                    "step": step_index,
                    "router": b["router"],
                    "branch_name": b["branch_name"],
                    "candidate_id": b["candidate_id"],
                    "provenance_id": b["provenance_id"],
                    "device_priority_rank": meta["priority_rank"],
                    "total_device_branches": meta["total_device_branches"],
                    "selected_peer": meta["selected_peer"],
                    "preference": meta["preference"],
                }
            )

        device_breakdown: dict[str, dict[str, Any]] = {}
        for router in routers:
            role = "on_path" if router in on_path_devices else "off_path"
            ctx = network_contexts.get(router, {"branches": [], "uncovered_guard_smt": None})
            compatible_raw = list(ctx.get("branches", []))
            compatible_raw.sort(
                key=lambda item: (
                    rank_index[(router, item["candidate_id"])]["_preference_key"],
                    item["branch_name"],
                    item["candidate_id"],
                )
            )
            compatible_entries: list[dict[str, Any]] = []
            for local_pos, item in enumerate(compatible_raw, 1):
                meta = rank_index[(router, item["candidate_id"])]
                ctx_guard = item.get("path_context_guard_smt", item["guard_smt"])
                ctx_fault = faults.describe(ctx_guard)
                compatible_entries.append(
                    {
                        "local_compatible_rank": local_pos,
                        "device_priority_rank": meta["priority_rank"],
                        "total_device_branches": meta["total_device_branches"],
                        "is_path_selected": (
                            router in on_path_selected
                            and on_path_selected[router]["candidate_id"]
                            == item["candidate_id"]
                        ),
                        "branch_name": item["branch_name"],
                        "candidate_id": item["candidate_id"],
                        "provenance_id": item["provenance_id"],
                        "selected_peer": meta["selected_peer"],
                        "selection_guard": meta["selection_guard"],
                        "selection_guard_smt": item["guard_smt"],
                        "path_context_fault": ctx_fault,
                        "preference": meta["preference"],
                        "subspecs": _compact_branch_subspecs(item),
                    }
                )

            selected_entry = None
            if router in on_path_selected:
                sel = on_path_selected[router]
                meta = rank_index[(router, sel["candidate_id"])]
                selected_entry = {
                    "device_priority_rank": meta["priority_rank"],
                    "total_device_branches": meta["total_device_branches"],
                    "branch_name": sel["branch_name"],
                    "candidate_id": sel["candidate_id"],
                    "provenance_id": sel["provenance_id"],
                    "selected_peer": meta["selected_peer"],
                    "selection_guard": meta["selection_guard"],
                    "preference": meta["preference"],
                    "subspecs": _compact_branch_subspecs(sel),
                }

            uncovered_smt = ctx.get("uncovered_guard_smt")
            device_breakdown[router] = {
                "router": router,
                "role": role,
                "selected_on_path_branch": selected_entry,
                "compatible_branch_count": len(compatible_entries),
                "compatible_branches": compatible_entries,
                "uncovered_fault_context": (
                    faults.describe(uncovered_smt) if uncovered_smt else None
                ),
            }

        folder_name = (
            f"priority_{position:03d}_"
            + "_".join(safe_name(node) for node in path["path"])
        )
        ranked_paths.append(
            {
                "priority_rank": path_priority_rank,
                "position": position,
                "folder": folder_name,
                "path": list(path["path"]),
                "outcome": path["outcome"],
                "fault_context": path_fault_context,
                "on_path_steps": on_path_steps,
                "on_path_intersection": on_path_intersection,
                "device_breakdown": device_breakdown,
            }
        )

    return {
        "schema_name": "tolerance-priority-subspecs",
        "schema_version": 1,
        "status": "PASS",
        "flow_id": result.get("flow_id", "flow"),
        "source": result["source"],
        "destination": destination,
        "final_node": result["final_node"],
        "vrf": vrf,
        "k": engine.report["scope"]["k"],
        "priority_semantics": (
            "no-failure RIB/BGP route-selection priority per device; "
            "end-to-end paths ordered lexicographically starting from source"
        ),
        "association_complete": result["association_complete"],
        "source_stage3_sha256": result["source_report_sha256"],
        "source_stage4_sha256": result.get("source_stage4_sha256"),
        "device_priorities": device_priorities,
        "path_count": len(ranked_paths),
        "paths": ranked_paths,
    }


def _render_index_text(payload: dict[str, Any]) -> str:
    lines = [
        "=" * 80,
        "PRIORITY-ORDERED FAULT-TOLERANCE SUBSPECIFICATIONS",
        "=" * 80,
        "",
        f"Flow: {payload['source']} -> {payload['final_node']} "
        f"(destination {payload['destination']}, VRF {payload['vrf']}, k={payload['k']})",
        "Ordering: no-failure route preference per device; paths ranked from source.",
        "",
        "Global per-device route priorities (no-failure preference order):",
    ]
    for router, branches in payload["device_priorities"].items():
        items = ", ".join(
            f"#{b['priority_rank']} {b['branch_name']} ({b['selection_guard']})"
            for b in branches
        )
        lines.append(f"  {router}: {items or '(none)'}")

    lines.extend(["", "Ranked end-to-end paths:"])
    for item in payload["paths"]:
        route_str = " -> ".join(item["path"])
        fault_str = _format_fault_summary(item["fault_context"])
        hops = ", ".join(
            f"{s['router']}=#{s['device_priority_rank']}({s['branch_name']})"
            for s in item["on_path_steps"]
        )
        lines.append(
            f"  Priority #{item['priority_rank']} ({item['outcome']}): {route_str}"
        )
        lines.append(f"    Hop priorities: {hops}")
        lines.append(f"    Fault condition: {fault_str}")
        lines.append(f"    Report: {item['folder']}/priority_subspecs.txt")
    return "\n".join(lines) + "\n"


def _render_path_text(item: dict[str, Any]) -> str:
    route_str = " -> ".join(item["path"])
    lines = [
        "=" * 80,
        f"PATH PRIORITY #{item['priority_rank']}: {route_str} ({item['outcome']})",
        "=" * 80,
        "",
        f"Fault condition: {_format_fault_summary(item['fault_context'])}",
        "",
        "1. On-path forwarding hops (with each device's global route priority):",
    ]
    for step in item["on_path_steps"]:
        lines.append(
            f"   - {step['router']}: branch {step['branch_name']} "
            f"(device priority #{step['device_priority_rank']}/{step['total_device_branches']}, "
            f"peer={step['selected_peer'] or 'local'})"
        )

    lines.extend(["", "2. On-path intersection subspecs (by config owner):"])
    on_path = item["on_path_intersection"]
    owners = sorted(
        {f["config_owner"] for f in on_path["fields"]}
        | {l["config_owner"] for l in on_path["lines"]}
    )
    if not owners:
        lines.append("   (no owned configuration targets on path)")
    for owner in owners:
        owner_fields = [f for f in on_path["fields"] if f["config_owner"] == owner]
        owner_lines = [l for l in on_path["lines"] if l["config_owner"] == owner]
        lines.append(f"   Owner {owner}: {len(owner_fields)} fields, {len(owner_lines)} lines")
        for f in owner_fields:
            text = "empty" if f["unrestricted"] else f["constraint"]
            lines.append(f"     [field] {f['target']}: {text}")

    lines.extend(
        [
            "",
            "3. Per-device priority breakdown under this path's fault condition:",
        ]
    )
    for router, info in item["device_breakdown"].items():
        role_label = "ON-PATH" if info["role"] == "on_path" else "OFF-PATH"
        lines.append(
            f"   Device {router} [{role_label}] — "
            f"{info['compatible_branch_count']} compatible branch(es):"
        )
        for br in info["compatible_branches"]:
            marker = " *SELECTED*" if br["is_path_selected"] else ""
            fault_str = _format_fault_summary(br["path_context_fault"])
            constrained_fields = [
                f for f in br["subspecs"]["fields"] if not f["unrestricted"]
            ]
            lines.append(
                f"     Priority #{br['device_priority_rank']}/{br['total_device_branches']} "
                f"(compatible #{br['local_compatible_rank']}): {br['branch_name']}{marker}"
            )
            lines.append(f"       Condition: {fault_str}")
            lines.append(
                f"       Subspecs: {len(constrained_fields)}/{len(br['subspecs']['fields'])} "
                f"constrained fields, {len(br['subspecs']['lines'])} lines"
            )
            for f in constrained_fields:
                lines.append(f"         - {f['config']}: {f['constraint']}")
    return "\n".join(lines) + "\n"


def _render_device_branches_text(router: str, info: dict[str, Any]) -> str:
    lines = [
        f"Device: {router} ({info['role']})",
        f"Compatible branches: {info['compatible_branch_count']}",
        "",
    ]
    for br in info["compatible_branches"]:
        marker = " [PATH-SELECTED]" if br["is_path_selected"] else ""
        lines.append(
            f"Priority #{br['device_priority_rank']}/{br['total_device_branches']} "
            f"(compatible #{br['local_compatible_rank']}): {br['branch_name']}{marker}"
        )
        lines.append(f"  Guard (original): {br['selection_guard']}")
        lines.append(f"  Guard (under path): {_format_fault_summary(br['path_context_fault'])}")
        lines.append("  Field-level subspecs:")
        for f in br["subspecs"]["fields"]:
            text = "empty" if f["unrestricted"] else f["constraint"]
            lines.append(f"    - {f['config']}: {text}")
        lines.append("  Line-level subspecs:")
        for l in br["subspecs"]["lines"]:
            text = "empty" if l["unrestricted"] else l["constraint"]
            lines.append(f"    - {l['line_group']}: {text}")
        lines.append("")
    return "\n".join(lines)


def write_priority_subspecs(payload: dict[str, Any], output: Path) -> Path:
    """Write structured JSON and operator-readable TXT reports."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "priority_subspecs.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    index_summary = {
        key: value
        for key, value in payload.items()
        if key != "paths"
    }
    index_summary["paths"] = [
        {
            "priority_rank": item["priority_rank"],
            "position": item["position"],
            "folder": item["folder"],
            "path": item["path"],
            "outcome": item["outcome"],
            "on_path_steps": item["on_path_steps"],
            "fault_summary": _format_fault_summary(item["fault_context"]),
            "report_json": f"{item['folder']}/priority_subspecs.json",
            "report_txt": f"{item['folder']}/priority_subspecs.txt",
        }
        for item in payload["paths"]
    ]
    (output / "index.json").write_text(
        json.dumps(index_summary, indent=2) + "\n", encoding="utf-8"
    )
    (output / "index.txt").write_text(_render_index_text(payload), encoding="utf-8")

    for item in payload["paths"]:
        path_dir = output / item["folder"]
        path_dir.mkdir(parents=True, exist_ok=True)
        (path_dir / "priority_subspecs.json").write_text(
            json.dumps(item, indent=2) + "\n", encoding="utf-8"
        )
        (path_dir / "priority_subspecs.txt").write_text(
            _render_path_text(item), encoding="utf-8"
        )

        # Write on-path intersection TXT per config owner
        on_path = item["on_path_intersection"]
        owners = sorted(
            {f["config_owner"] for f in on_path["fields"]}
            | {l["config_owner"] for l in on_path["lines"]}
        )
        for owner in owners:
            owner_dir = path_dir / "on_path" / safe_name(owner)
            owner_dir.mkdir(parents=True, exist_ok=True)
            save_field_level_subspecs(
                owner_dir / "field_level_subspecs.txt",
                {
                    f["target"]: {"empty" if f["unrestricted"] else f["constraint"]}
                    for f in on_path["fields"]
                    if f["config_owner"] == owner
                },
            )
            save_line_level_subspecs(
                owner_dir / "line_level_subspecs.txt",
                {
                    l["target"]: {"empty" if l["unrestricted"] else l["constraint"]}
                    for l in on_path["lines"]
                    if l["config_owner"] == owner
                },
            )

        # Write per-device priority-ordered branch subspecs
        for router, info in item["device_breakdown"].items():
            dev_dir = path_dir / "devices" / safe_name(router)
            dev_dir.mkdir(parents=True, exist_ok=True)
            (dev_dir / "priority_branches.txt").write_text(
                _render_device_branches_text(router, info), encoding="utf-8"
            )
    return output
