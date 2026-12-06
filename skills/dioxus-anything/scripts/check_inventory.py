#!/usr/bin/env python3
"""Check ledger structure and reconcile an independently gathered discovery list.

The inputs still need review for exhaustive discovery and evidence quality.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path, PureWindowsPath
import sys
from typing import Any


COLLECTIONS = ("surfaces", "features", "journeys", "slices", "unknowns")
ENTITY_COLLECTIONS = ("surfaces", "features", "journeys", "slices")
DISCOVERY_PASSES = ("source", "runtime", "supporting")
KIND_NAMES = {
    "surfaces": "surface",
    "features": "feature",
    "journeys": "journey",
    "slices": "slice",
}


def _quoted(value: str, limit: int = 140) -> str:
    rendered = json.dumps(value, ensure_ascii=True)
    if len(rendered) > limit:
        return rendered[: limit - 3] + "..."
    return rendered


def _has_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _label(kind: str, item: Any, index: int) -> str:
    if isinstance(item, dict):
        identifier = item.get("id")
        if _has_text(identifier):
            return f"{kind} id={_quoted(identifier)}"
    return f"{kind}[{index}]"


def _resolve_local_file(
    root: Path, value: str, *, nonempty: bool
) -> tuple[Path | None, str | None]:
    """Resolve a ledger path while keeping it inside its declared root."""
    if not value or "\x00" in value:
        return None, "must name a relative file"

    normalized = value.replace("\\", "/")
    windows_path = PureWindowsPath(value)
    if normalized.startswith("/") or windows_path.drive or windows_path.root:
        return None, "must be relative"

    parts = normalized.split("/")
    if any(part == ".." for part in parts):
        return None, "contains forbidden '..'"

    parts = [part for part in parts if part not in ("", ".")]
    if not parts:
        return None, "must name a file"

    try:
        resolved = root.joinpath(*parts).resolve(strict=False)
        resolved.relative_to(root)
    except ValueError:
        return None, "resolves outside the permitted directory"
    except (OSError, RuntimeError):
        return None, "cannot be resolved safely"

    try:
        if not resolved.is_file():
            return None, "does not exist or is not a regular file"
        if nonempty and resolved.stat().st_size == 0:
            return None, "must not be empty"
    except OSError:
        return None, "cannot be checked safely"
    return resolved, None


def _require_text(
    item: dict[str, Any], field: str, label: str, errors: list[str]
) -> str | None:
    value = item.get(field)
    if not _has_text(value):
        errors.append(f"{label}: '{field}' must be a nonempty string")
        return None
    return value


def _require_list(
    item: dict[str, Any],
    field: str,
    label: str,
    errors: list[str],
    *,
    nonempty: bool = False,
) -> list[Any] | None:
    value = item.get(field)
    if not isinstance(value, list):
        errors.append(f"{label}: '{field}' must be an array")
        return None
    if nonempty and not value:
        errors.append(f"{label}: '{field}' must not be empty")
    return value


def _check_file(
    value: Any,
    root: Path,
    label: str,
    field: str,
    errors: list[str],
    *,
    nonempty: bool = False,
) -> None:
    if not isinstance(value, str):
        errors.append(f"{label}: '{field}' path must be a string")
        return
    _, problem = _resolve_local_file(root, value, nonempty=nonempty)
    if problem:
        errors.append(
            f"{label}: '{field}' path {_quoted(value)} {problem}"
        )


def _read_id_references(
    values: list[Any] | None,
    field: str,
    label: str,
    errors: list[str],
) -> list[str]:
    references: list[str] = []
    if values is None:
        return references
    for index, value in enumerate(values):
        if not _has_text(value):
            errors.append(
                f"{label}: '{field}[{index}]' must be a nonempty ID string"
            )
            continue
        references.append(value)
    return references


def _read_entities(
    collection_name: str,
    values: list[Any],
    errors: list[str],
) -> tuple[list[tuple[str | None, str, dict[str, Any]]], dict[str, dict[str, Any]]]:
    kind = KIND_NAMES[collection_name]
    records: list[tuple[str | None, str, dict[str, Any]]] = []
    by_id: dict[str, dict[str, Any]] = {}

    for index, value in enumerate(values):
        if not isinstance(value, dict):
            errors.append(f"{kind}[{index}]: entry must be an object")
            continue
        label = _label(kind, value, index)
        identifier = value.get("id")
        if not _has_text(identifier):
            errors.append(f"{label}: 'id' must be a nonempty string")
            identifier = None
        elif identifier in by_id:
            errors.append(f"{label}: duplicate {kind} ID")
        else:
            by_id[identifier] = value
        records.append((identifier, label, value))

    return records, by_id


def validate(
    document: Any,
    ref_root: Path,
    evidence_root: Path,
    *,
    discovery: dict[str, Any] | None = None,
) -> tuple[list[str], dict[str, int]]:
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["ledger: top level must be an object"], {
            name: 0 for name in COLLECTIONS
        }

    collections: dict[str, list[Any]] = {}
    counts: dict[str, int] = {}
    for name in COLLECTIONS:
        value = document.get(name)
        if not isinstance(value, list):
            errors.append(f"ledger: '{name}' must be an array")
            collections[name] = []
            counts[name] = 0
            continue
        collections[name] = value
        counts[name] = len(value)
        if name in ENTITY_COLLECTIONS and not value:
            errors.append(f"ledger: '{name}' must not be empty")

    records: dict[str, list[tuple[str | None, str, dict[str, Any]]]] = {}
    indexes: dict[str, dict[str, dict[str, Any]]] = {}
    for name in ENTITY_COLLECTIONS:
        records[name], indexes[name] = _read_entities(
            name, collections[name], errors
        )

    surface_feature_refs: list[tuple[str, list[str]]] = []
    feature_journey_refs: list[tuple[str, list[str]]] = []
    journey_slice_refs: list[tuple[str, str]] = []

    for _, label, surface in records["surfaces"]:
        _require_text(surface, "entry", label, errors)
        _check_file(surface.get("source"), ref_root, label, "source", errors)

        has_features = "features" in surface
        has_exclusion = "exclusion" in surface
        if has_features == has_exclusion:
            errors.append(
                f"{label}: provide exactly one of 'features' or 'exclusion'"
            )

        if has_features:
            values = _require_list(
                surface, "features", label, errors, nonempty=True
            )
            surface_feature_refs.append(
                (
                    label,
                    _read_id_references(values, "features", label, errors),
                )
            )

        if has_exclusion:
            exclusion = surface.get("exclusion")
            if not isinstance(exclusion, dict):
                errors.append(f"{label}: 'exclusion' must be an object")
                continue
            _require_text(exclusion, "reason", label, errors)
            _check_file(
                exclusion.get("evidence"),
                evidence_root,
                label,
                "exclusion.evidence",
                errors,
                nonempty=True,
            )

    for _, label, feature in records["features"]:
        source_paths = _require_list(
            feature, "sources", label, errors, nonempty=True
        )
        if source_paths is not None:
            for path in source_paths:
                _check_file(path, ref_root, label, "sources", errors)

        journey_values = _require_list(
            feature, "journeys", label, errors, nonempty=True
        )
        feature_journey_refs.append(
            (
                label,
                _read_id_references(
                    journey_values, "journeys", label, errors
                ),
            )
        )
        _require_text(feature, "summary", label, errors)

    for _, label, journey in records["journeys"]:
        _require_text(journey, "expected", label, errors)
        evidence_paths = _require_list(
            journey, "evidence", label, errors, nonempty=True
        )
        if evidence_paths is not None:
            for path in evidence_paths:
                _check_file(
                    path, evidence_root, label, "evidence", errors, nonempty=True
                )

        slice_id = journey.get("slice")
        if not _has_text(slice_id):
            errors.append(f"{label}: 'slice' must be a nonempty ID string")
        else:
            journey_slice_refs.append((label, slice_id))

    for _, label, slice_item in records["slices"]:
        _require_text(slice_item, "implementation", label, errors)
        _require_text(slice_item, "verification", label, errors)

    unknowns = collections["unknowns"]
    if unknowns:
        errors.append(
            f"unknowns: {len(unknowns)} unresolved item(s); "
            "the array must be empty for exit 0"
        )

    referenced_features: set[str] = set()
    for label, references in surface_feature_refs:
        for reference in references:
            if reference not in indexes["features"]:
                errors.append(
                    f"{label}: references unknown feature ID={_quoted(reference)}"
                )
            else:
                referenced_features.add(reference)

    referenced_journeys: set[str] = set()
    for label, references in feature_journey_refs:
        for reference in references:
            if reference not in indexes["journeys"]:
                errors.append(
                    f"{label}: references unknown journey ID={_quoted(reference)}"
                )
            else:
                referenced_journeys.add(reference)

    referenced_slices: set[str] = set()
    for label, reference in journey_slice_refs:
        if reference not in indexes["slices"]:
            errors.append(
                f"{label}: references unknown slice ID={_quoted(reference)}"
            )
        else:
            referenced_slices.add(reference)

    for identifier in indexes["features"]:
        if identifier not in referenced_features:
            errors.append(
                f"feature id={_quoted(identifier)}: not referenced by a surface"
            )
    for identifier in indexes["journeys"]:
        if identifier not in referenced_journeys:
            errors.append(
                f"journey id={_quoted(identifier)}: not referenced by a feature"
            )
    for identifier in indexes["slices"]:
        if identifier not in referenced_slices:
            errors.append(
                f"slice id={_quoted(identifier)}: not referenced by a journey"
            )

    if discovery is not None:
        _check_discovery(discovery, document, indexes, evidence_root, errors)

    return errors, counts


def _journeys_for_surface(
    surface: dict[str, Any], features: dict[str, dict[str, Any]]
) -> set[str]:
    journeys: set[str] = set()
    feature_ids = surface.get("features")
    if isinstance(feature_ids, list):
        for feature_id in feature_ids:
            if isinstance(feature_id, str) and feature_id in features:
                values = features[feature_id].get("journeys")
                if isinstance(values, list):
                    journeys.update(value for value in values if isinstance(value, str))
    return journeys


def _check_discovery(
    discovery: dict[str, Any],
    ledger: dict[str, Any],
    indexes: dict[str, dict[str, dict[str, Any]]],
    evidence_root: Path,
    errors: list[str],
) -> None:
    revision = _require_text(discovery, "source_revision", "discovery", errors)
    ledger_revision = _require_text(ledger, "source_revision", "ledger", errors)
    if revision and ledger_revision and revision != ledger_revision:
        errors.append("discovery: 'source_revision' does not match the ledger")

    passes = discovery.get("passes")
    if not isinstance(passes, dict):
        errors.append("discovery: 'passes' must be an object")
        return
    for name in sorted(passes.keys() - set(DISCOVERY_PASSES)):
        errors.append(f"discovery: unknown pass {_quoted(name)}")

    surface_journeys = {
        identifier: _journeys_for_surface(surface, indexes["features"])
        for identifier, surface in indexes["surfaces"].items()
    }
    for name in DISCOVERY_PASSES:
        label = f"discovery.{name}"
        review = passes.get(name)
        if not isinstance(review, dict):
            errors.append(f"{label}: required pass must be an object")
            continue
        _check_file(
            review.get("evidence"), evidence_root, label, "evidence", errors, nonempty=True
        )
        candidates = _require_list(
            review, "candidates", label, errors, nonempty=name == "runtime"
        )
        if candidates == [] and name != "runtime":
            _require_text(review, "empty_reason", label, errors)
        seen: set[tuple[str, str | None]] = set()
        has_linked_journey = False
        for index, candidate in enumerate(candidates or []):
            record = f"{label}.candidates[{index}]"
            if not isinstance(candidate, dict):
                errors.append(f"{record}: entry must be an object")
                continue
            surface = _require_text(candidate, "surface", record, errors)
            journey = None
            if "journey" in candidate:
                journey = _require_text(candidate, "journey", record, errors)
            if surface is None:
                continue
            key = (surface, journey)
            if key in seen:
                errors.append(
                    f"{record}: duplicate candidate for surface {_quoted(surface)}"
                )
                continue
            seen.add(key)
            if surface not in surface_journeys:
                errors.append(
                    f"{record}: discovered surface {_quoted(surface)} is missing from the ledger"
                )
            elif journey is not None:
                if journey not in indexes["journeys"]:
                    errors.append(
                        f"{record}: discovered journey {_quoted(journey)} is missing from the ledger"
                    )
                elif journey not in surface_journeys[surface]:
                    errors.append(
                        f"{record}: discovered journey {_quoted(journey)} is not linked "
                        f"to surface {_quoted(surface)}"
                    )
                else:
                    has_linked_journey = True
            elif name == "runtime" and "exclusion" not in indexes["surfaces"][surface]:
                errors.append(f"{record}: runtime candidate requires a journey")
        if name == "runtime" and candidates and not has_linked_journey:
            errors.append(f"{label}: must include a candidate with a linked journey")



def _directory(path: Path, option: str) -> Path:
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError(f"{option} must name an existing directory") from None
    if not resolved.is_dir():
        raise ValueError(f"{option} must name an existing directory")
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate structural coverage in a source-first ledger."
    )
    parser.add_argument("--ref", required=True, type=Path)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    parser.add_argument(
        "--discovery", type=Path, help="independent discovery manifest for full-app coverage"
    )
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args(argv)

    try:
        ref_root = _directory(args.ref, "--ref")
        evidence_root = _directory(args.evidence_dir, "--evidence-dir")
    except ValueError as error:
        print(f"INVALID: {error}", file=sys.stderr)
        return 2

    try:
        with args.ledger.open("r", encoding="utf-8") as ledger_file:
            document = json.load(ledger_file)
    except FileNotFoundError:
        print("INVALID: ledger file does not exist", file=sys.stderr)
        return 2
    except (OSError, UnicodeError):
        print("INVALID: ledger file could not be read as UTF-8", file=sys.stderr)
        return 2
    except json.JSONDecodeError as error:
        print(
            "INVALID: ledger is not valid JSON "
            f"(line {error.lineno}, column {error.colno})",
            file=sys.stderr,
        )
        return 2

    discovery = None
    if args.discovery is not None:
        try:
            with args.discovery.open("r", encoding="utf-8") as discovery_file:
                discovery = json.load(discovery_file)
        except (OSError, UnicodeError, json.JSONDecodeError):
            print("INVALID: discovery file could not be read as UTF-8 JSON", file=sys.stderr)
            return 2
        if not isinstance(discovery, dict):
            print("INVALID: discovery top level must be an object", file=sys.stderr)
            return 2

    errors, counts = validate(document, ref_root, evidence_root, discovery=discovery)
    count_summary = ", ".join(
        f"{name}={counts[name]}" for name in COLLECTIONS
    )
    if errors:
        print(
            f"INVALID: structural coverage has {len(errors)} issue(s) "
            f"({count_summary})"
        )
        for error in errors:
            print(f"- {error}")
        return 1

    if discovery is not None:
        print("All candidates in the supplied discovery passes are reconciled.")
    print(
        "VALID: structural coverage is consistent "
        f"({count_summary}); exhaustive discovery is not proven."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
