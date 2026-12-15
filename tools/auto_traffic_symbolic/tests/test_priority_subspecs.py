"""Unit and integration tests for priority-ordered Stage 4_plus subspecs."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from forwarding.priority_subspecs import route_preference_key

ROOT = Path(__file__).resolve().parent.parent
Q2_WORK = ROOT / "runs" / "q2_github_fields_20261214" / "work"


class RoutePreferenceKeyTest(unittest.TestCase):
    def test_lpm_and_admin_distance_take_precedence(self) -> None:
        longer = route_preference_key(
            prefix="5.5.5.5/32", protocol="BGP", attributes={"administrativeCost": 20}
        )
        shorter = route_preference_key(
            prefix="5.5.5.0/24", protocol="CONNECTED", attributes={"administrativeCost": 0}
        )
        self.assertLess(longer, shorter)

        connected = route_preference_key(
            prefix="5.5.5.5/32", protocol="CONNECTED", attributes={"administrativeCost": 0}
        )
        self.assertLess(connected, longer)

    def test_bgp_selection_order_lp_aspath_origin_med_router_id(self) -> None:
        lp200 = route_preference_key(
            prefix="5.5.5.5/32",
            protocol="BGP",
            attributes={"administrativeCost": 20, "localPreference": 200, "asPath": [1, 2]},
        )
        lp150 = route_preference_key(
            prefix="5.5.5.5/32",
            protocol="BGP",
            attributes={"administrativeCost": 20, "localPreference": 150, "asPath": [1]},
        )
        self.assertLess(lp200, lp150)

        short_as = route_preference_key(
            prefix="5.5.5.5/32",
            protocol="BGP",
            attributes={"administrativeCost": 20, "localPreference": 100, "asPath": [1]},
        )
        long_as = route_preference_key(
            prefix="5.5.5.5/32",
            protocol="BGP",
            attributes={"administrativeCost": 20, "localPreference": 100, "asPath": [1, 2]},
        )
        self.assertLess(short_as, long_as)

        rid_low = route_preference_key(
            prefix="5.5.5.5/32",
            protocol="BGP",
            attributes={
                "administrativeCost": 20,
                "localPreference": 100,
                "asPath": [1, 2],
                "originType": "incomplete",
                "metric": 0,
                "originatorIp": "192.0.2.3",
            },
        )
        rid_high = route_preference_key(
            prefix="5.5.5.5/32",
            protocol="BGP",
            attributes={
                "administrativeCost": 20,
                "localPreference": 100,
                "asPath": [1, 2],
                "originType": "incomplete",
                "metric": 0,
                "originatorIp": "192.0.2.4",
            },
        )
        self.assertLess(rid_low, rid_high)


class PrioritySubspecsQ2IntegrationTest(unittest.TestCase):
    @unittest.skipUnless(Q2_WORK.is_dir() and shutil.which("z3"), "Q2 fixture or z3 unavailable")
    def test_q2_paths_and_per_device_priorities(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "4_plus_priority"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "4_plus_priority_subspecs.py"),
                    str(Q2_WORK),
                    "--k",
                    "2",
                    "--source",
                    "d",
                    "--destination",
                    "5.5.5.5/32",
                    "--final-node",
                    "x",
                    "--output",
                    str(out),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            payload = json.loads((out / "priority_subspecs.json").read_text(encoding="utf-8"))

            # Global per-device no-failure priority order
            dev_p = payload["device_priorities"]
            self.assertEqual([b["branch_name"] for b in dev_p["d"]], ["d-x", "d-a-x", "d-b-x"])
            self.assertEqual([b["branch_name"] for b in dev_p["a"]], ["a-x", "a-s", "a-d-x"])
            self.assertEqual([b["branch_name"] for b in dev_p["b"]], ["b-x", "b-s", "b-d-x"])
            self.assertEqual([b["branch_name"] for b in dev_p["s"]], ["s"])
            self.assertEqual([b["branch_name"] for b in dev_p["x"]], ["x"])

            # End-to-end paths sorted by source (d) priority: d->x (#1), d->a->x (#2), d->b->x (#3)
            paths = payload["paths"]
            self.assertEqual([p["path"] for p in paths], [["d", "x"], ["d", "a", "x"], ["d", "b", "x"]])
            self.assertEqual([p["priority_rank"] for p in paths], [1, 2, 3])

            # Under Priority #1 (d -> x): d and x are on_path; a, b, s are off_path with ranked compatible branches
            p1 = paths[0]
            self.assertEqual(p1["device_breakdown"]["d"]["role"], "on_path")
            self.assertEqual(p1["device_breakdown"]["d"]["selected_on_path_branch"]["device_priority_rank"], 1)
            self.assertEqual(p1["device_breakdown"]["a"]["role"], "off_path")
            self.assertEqual(
                [b["branch_name"] for b in p1["device_breakdown"]["a"]["compatible_branches"]],
                ["a-x", "a-s", "a-d-x"],
            )
            self.assertEqual(
                [b["branch_name"] for b in p1["device_breakdown"]["b"]["compatible_branches"]],
                ["b-x", "b-s", "b-d-x"],
            )

            # Under Priority #2 (d -> a -> x): ¬d_x filters out b-d-x on off-path device b
            p2 = paths[1]
            self.assertEqual(p2["device_breakdown"]["d"]["selected_on_path_branch"]["device_priority_rank"], 2)
            self.assertEqual(p2["device_breakdown"]["a"]["role"], "on_path")
            self.assertEqual(p2["device_breakdown"]["a"]["selected_on_path_branch"]["device_priority_rank"], 1)
            self.assertEqual(p2["device_breakdown"]["b"]["role"], "off_path")
            self.assertEqual(
                [b["branch_name"] for b in p2["device_breakdown"]["b"]["compatible_branches"]],
                ["b-x", "b-s"],
            )

            # Under Priority #3 (d -> b -> x): d is #3, b is #1
            p3 = paths[2]
            self.assertEqual(p3["device_breakdown"]["d"]["selected_on_path_branch"]["device_priority_rank"], 3)
            self.assertEqual(p3["device_breakdown"]["b"]["role"], "on_path")
            self.assertEqual(p3["device_breakdown"]["b"]["selected_on_path_branch"]["device_priority_rank"], 1)

            # Check human-readable outputs exist
            self.assertTrue((out / "index.txt").is_file())
            self.assertTrue((out / "priority_001_d_x" / "priority_subspecs.txt").is_file())
            self.assertTrue((out / "priority_001_d_x" / "devices" / "a" / "priority_branches.txt").is_file())


if __name__ == "__main__":
    unittest.main()
