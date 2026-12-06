#!/usr/bin/env python3
"""Standard-library CLI tests for the source-first inventory checker."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "skills" / "dioxus-anything" / "scripts" / "check_inventory.py"


def valid_ledger() -> dict[str, object]:
    return {
        "source_revision": "source-pin",
        "surfaces": [
            {
                "id": "surface-main",
                "entry": "Desktop startup",
                "source": "src/main.py",
                "features": ["feature-main"],
            }
        ],
        "features": [
            {
                "id": "feature-main",
                "summary": "Open the main window",
                "sources": ["src/main.py"],
                "journeys": ["journey-main"],
            }
        ],
        "journeys": [
            {
                "id": "journey-main",
                "expected": "The main window becomes visible",
                "evidence": ["proofs/첫 실행 — café.txt"],
                "slice": "slice-main",
            }
        ],
        "slices": [
            {
                "id": "slice-main",
                "implementation": "Create the Dioxus main window",
                "verification": "The window is visible in the smoke run",
            }
        ],
        "unknowns": [],
    }


class InventoryCheckerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.ref = self.root / "ref"
        self.evidence = self.root / "analysis evidence"
        self.ref.mkdir()
        self.evidence.mkdir()
        (self.ref / "src").mkdir()
        (self.evidence / "proofs").mkdir()
        (self.ref / "src" / "main.py").write_text(
            "def main():\n    return None\n", encoding="utf-8"
        )
        (self.evidence / "proofs" / "첫 실행 — café.txt").write_text(
            "private evidence marker that must never be printed",
            encoding="utf-8",
        )
        self.ledger_path = self.root / "ledger.json"
        self.discovery_path = self.root / "discovery.json"
        for name in ("source", "runtime", "supporting"):
            (self.evidence / "proofs" / f"{name}.txt").write_text(
                f"{name} observations", encoding="utf-8"
            )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_checker(
        self, ledger: dict[str, object], discovery: dict | None = None
    ) -> subprocess.CompletedProcess[str]:
        self.ledger_path.write_text(
            json.dumps(ledger, ensure_ascii=False), encoding="utf-8"
        )
        extras = []
        if discovery is not None:
            self.discovery_path.write_text(json.dumps(discovery), encoding="utf-8")
            extras = ["--discovery", str(self.discovery_path)]
        return subprocess.run(
            [
                sys.executable,
                str(CHECKER),
                "--ref",
                str(self.ref),
                "--evidence-dir",
                str(self.evidence),
                *extras,
                str(self.ledger_path),
            ],
            text=True,
            capture_output=True,
            check=False,
        )

    def discovery(self) -> dict:
        return {
            "source_revision": "source-pin",
            "passes": {
                name: {
                    "evidence": f"proofs/{name}.txt",
                    "candidates": (
                        [{"surface": "surface-main", "journey": "journey-main"}]
                        if name == "runtime"
                        else [{"surface": "surface-main"}]
                    ),
                }
                for name in ("source", "runtime", "supporting")
            },
        }

    def test_discovery_reconciles_the_three_passes(self) -> None:
        result = self.run_checker(valid_ledger(), self.discovery())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("supplied discovery passes are reconciled", result.stdout)

    def test_discovery_finds_missing_entry_and_missing_state_variant(self) -> None:
        ledger = valid_ledger()
        self.assertEqual(self.run_checker(ledger).returncode, 0)
        discovery = self.discovery()
        discovery["passes"]["source"]["candidates"].append({"surface": "mobile-file-upload"})
        discovery["passes"]["supporting"]["candidates"].append(
            {"surface": "surface-main", "journey": "restore-after-dead-session"}
        )
        result = self.run_checker(ledger, discovery)
        self.assertEqual(result.returncode, 1)
        self.assertIn('discovered surface "mobile-file-upload" is missing', result.stdout)
        self.assertIn('discovered journey "restore-after-dead-session" is missing', result.stdout)

    def test_existing_journey_must_be_linked_to_the_discovered_surface(self) -> None:
        ledger = valid_ledger()
        ledger["surfaces"].append(
            {
                "id": "surface-excluded",
                "entry": "Other entry",
                "source": "src/main.py",
                "exclusion": {"reason": "Out of scope", "evidence": "proofs/source.txt"},
            }
        )
        discovery = self.discovery()
        discovery["passes"]["runtime"]["candidates"].append(
            {"surface": "surface-excluded", "journey": "journey-main"}
        )
        result = self.run_checker(ledger, discovery)
        self.assertEqual(result.returncode, 1)
        self.assertIn('journey "journey-main" is not linked to surface "surface-excluded"', result.stdout)

    def test_discovery_requires_matching_revision_passes_and_evidence(self) -> None:
        discovery = self.discovery()
        discovery["source_revision"] = "older-pin"
        del discovery["passes"]["supporting"]
        discovery["passes"]["runtime"]["evidence"] = "proofs/missing-runtime.txt"
        result = self.run_checker(valid_ledger(), discovery)
        self.assertEqual(result.returncode, 1)
        self.assertIn("'source_revision' does not match", result.stdout)
        self.assertIn("discovery.supporting: required pass", result.stdout)
        self.assertIn("proofs/missing-runtime.txt", result.stdout)

    def test_runtime_candidates_must_include_a_linked_journey(self) -> None:
        discovery = self.discovery()
        discovery["passes"]["runtime"]["candidates"] = [{"surface": "surface-main"}]
        result = self.run_checker(valid_ledger(), discovery)
        self.assertEqual(result.returncode, 1)
        self.assertIn("runtime candidate requires a journey", result.stdout)
        self.assertIn("must include a candidate with a linked journey", result.stdout)

    def test_intact_ledger_accepts_spaces_and_unicode_paths(self) -> None:
        result = self.run_checker(valid_ledger())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("surfaces=1", result.stdout)
        self.assertIn("unknowns=0", result.stdout)
        self.assertIn("exhaustive discovery is not proven", result.stdout)
        self.assertNotIn("private evidence marker", result.stdout + result.stderr)

    def test_missing_journey_reference_names_failing_ids(self) -> None:
        ledger = valid_ledger()
        ledger["features"][0]["journeys"] = ["journey-missing"]  # type: ignore[index]
        result = self.run_checker(ledger)
        self.assertEqual(result.returncode, 1)
        self.assertIn("feature-main", result.stdout)
        self.assertIn("journey-missing", result.stdout)
        self.assertIn("journey-main", result.stdout)

    def test_surface_cannot_drop_an_entry_without_mapping_or_exclusion(self) -> None:
        ledger = valid_ledger()
        surface = ledger["surfaces"][0]  # type: ignore[index]
        del surface["features"]
        result = self.run_checker(ledger)
        self.assertEqual(result.returncode, 1)
        self.assertIn("surface-main", result.stdout)
        self.assertIn("exactly one of 'features' or 'exclusion'", result.stdout)

    def test_missing_evidence_fails_without_printing_evidence_contents(self) -> None:
        ledger = valid_ledger()
        ledger["journeys"][0]["evidence"] = ["proofs/missing.txt"]  # type: ignore[index]
        result = self.run_checker(ledger)
        self.assertEqual(result.returncode, 1)
        self.assertIn("journey-main", result.stdout)
        self.assertIn("proofs/missing.txt", result.stdout)
        self.assertNotIn("private evidence marker", result.stdout + result.stderr)

    def test_empty_observation_and_exclusion_evidence_fail(self) -> None:
        empty = "proofs/empty.txt"
        (self.evidence / empty).touch()
        ledger = valid_ledger()
        ledger["journeys"][0]["evidence"] = [empty]  # type: ignore[index]
        ledger["surfaces"].append(  # type: ignore[union-attr]
            {
                "id": "surface-excluded",
                "entry": "Unavailable mode",
                "source": "src/main.py",
                "exclusion": {"reason": "Unavailable in this version", "evidence": empty},
            }
        )
        result = self.run_checker(ledger)
        self.assertEqual(result.returncode, 1)
        self.assertIn('journey id="journey-main"', result.stdout)
        self.assertIn('surface id="surface-excluded"', result.stdout)
        self.assertEqual(result.stdout.count("must not be empty"), 2)

    def test_nonempty_unknowns_block_success_without_echoing_unknown_text(self) -> None:
        ledger = valid_ledger()
        ledger["unknowns"] = ["unknown private detail"]  # type: ignore[assignment]
        result = self.run_checker(ledger)
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknowns=1", result.stdout)
        self.assertIn("must be empty for exit 0", result.stdout)
        self.assertNotIn("unknown private detail", result.stdout + result.stderr)

    def test_exclusion_requires_a_reason_and_local_evidence(self) -> None:
        ledger = valid_ledger()
        ledger["surfaces"].append(  # type: ignore[union-attr]
            {
                "id": "surface-unsupported",
                "entry": "Unsupported mode",
                "source": "src/main.py",
                "exclusion": {
                    "reason": "Mode is not supported by the original product",
                    "evidence": "proofs/첫 실행 — café.txt",
                },
            }
        )
        result = self.run_checker(ledger)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_literal_parent_path_is_rejected(self) -> None:
        ledger = valid_ledger()
        ledger["features"][0]["sources"] = ["../outside.py"]  # type: ignore[index]
        result = self.run_checker(ledger)
        self.assertEqual(result.returncode, 1)
        self.assertIn("feature-main", result.stdout)
        self.assertIn("forbidden '..'", result.stdout)

    def test_symlink_escape_is_rejected(self) -> None:
        outside = self.root / "outside.py"
        outside.write_text("outside\n", encoding="utf-8")
        link = self.ref / "source-link.py"
        try:
            link.symlink_to(outside)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"symlinks are unavailable: {error.__class__.__name__}")
        ledger = valid_ledger()
        ledger["surfaces"][0]["source"] = "source-link.py"  # type: ignore[index]
        result = self.run_checker(ledger)
        self.assertEqual(result.returncode, 1)
        self.assertIn("surface-main", result.stdout)
        self.assertIn("outside the permitted directory", result.stdout)

    def test_orphans_and_duplicate_ids_are_reported(self) -> None:
        ledger = valid_ledger()
        ledger["surfaces"].append(  # type: ignore[union-attr]
            {
                "id": "surface-main",
                "entry": "Duplicate entry",
                "source": "src/main.py",
                "features": ["feature-main"],
            }
        )
        ledger["features"][0]["journeys"] = []  # type: ignore[index]
        ledger["journeys"][0]["slice"] = "slice-missing"  # type: ignore[index]
        result = self.run_checker(ledger)
        self.assertEqual(result.returncode, 1)
        self.assertIn("duplicate surface ID", result.stdout)
        self.assertIn("journey-main", result.stdout)
        self.assertIn("slice-main", result.stdout)

    def test_malformed_collection_types_are_reported_without_traceback(self) -> None:
        ledger = valid_ledger()
        ledger["surfaces"] = "not-an-array"  # type: ignore[assignment]
        result = self.run_checker(ledger)
        self.assertEqual(result.returncode, 1)
        self.assertIn("'surfaces' must be an array", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
