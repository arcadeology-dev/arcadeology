"""Persist and summarize graphics processing results for captured sessions."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from .i18n import tr


PROCESSING_FILE = "processing.json"
REPORTS_BY_GRAPHICS = {
    "m4": ("sprites_report.json", "tilemaps_report.json"),
    "bublbobl": ("bublbobl_report.json",),
    "konami88": ("88games_report.json",),
    "cps1": ("cps1_report.json",),
    "cps2": ("cps2_report.json",),
    "neogeo": ("neogeo_report.json",),
    "megadrive": ("megadrive_report.json",),
}


def report_session_names(report: dict[str, Any]) -> list[str]:
    names = []
    for key in ("sessioni", "sessions"):
        entries = report.get(key, [])
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, dict):
                name = entry.get("sessione") or entry.get("session")
            else:
                name = entry
            if isinstance(name, str) and name not in names:
                names.append(name)
    name = report.get("session")
    if isinstance(name, str) and name not in names:
        names.append(name)
    return names


def _count(record: dict[str, Any], key: str, report_name: str) -> int:
    value = record.get(key)
    if not isinstance(value, int):
        raise ValueError(tr("Invalid field {key!r} in {report}").format(key=key, report=report_name))
    return value


def summarize_graphics_report(report_name: str, report: dict[str, Any]) -> str:
    if report_name == "sprites_report.json":
        counts = report.get("conteggi")
        if not isinstance(counts, dict):
            raise ValueError(tr("Sprite counts missing in {report}").format(report=report_name))
        return tr("Sprites: {observed} observed, {static} static, {manual} manual, {unknown} unknown").format(
            observed=_count(counts, 'osservato', report_name), static=_count(counts, 'statico', report_name),
            manual=_count(counts, 'manual', report_name), unknown=_count(counts, 'sconosciuto', report_name))

    if report_name == "tilemaps_report.json":
        summaries = []
        for key, label in (("chars", tr("characters")), ("tiles", tr("backgrounds"))):
            stats = report.get(key)
            if not isinstance(stats, dict):
                raise ValueError(tr("{key} statistics missing in {report}").format(key=key, report=report_name))
            seen = _count(stats, "visti", report_name)
            nonempty = _count(stats, "non_vuoti", report_name)
            coverage = stats.get("copertura_pct")
            if not isinstance(coverage, (int, float)):
                raise ValueError(tr("Invalid {key} coverage in {report}").format(key=key, report=report_name))
            summaries.append(f"{label} {seen}/{nonempty} ({coverage:g}%)")
        return "Tilemap: " + ", ".join(summaries)

    if report_name == "bublbobl_report.json":
        seen = _count(report, "chars_seen", report_name)
        nonempty = _count(report, "chars_nonempty", report_name)
        coverage = report.get("coverage_pct")
        if not isinstance(coverage, (int, float)):
            raise ValueError(tr("Invalid character coverage in {report}").format(report=report_name))
        unknown = _count(report, "groups_with_unknown_chars", report_name)
        return tr("Characters {seen}/{nonempty} ({coverage}%), unknown groups {unknown}").format(
            seen=seen, nonempty=nonempty, coverage=f"{coverage:g}", unknown=unknown)

    if report_name == "88games_report.json":
        assets = report.get("assets")
        if not isinstance(assets, dict):
            raise ValueError(tr("Assets missing in {report}").format(report=report_name))
        labels = {
            "sprites": "sprite",
            "tile_fix": "FIX",
            "tile_a": "tile A",
            "tile_b": "tile B",
            "zoom": "zoom",
        }
        summaries = []
        for key, label in labels.items():
            asset = assets.get(key)
            if not isinstance(asset, dict):
                raise ValueError(tr("Asset {key} missing in {report}").format(key=key, report=report_name))
            observed = _count(asset, "observed", report_name)
            nonempty = _count(asset, "nonempty", report_name)
            summaries.append(f"{label} {observed}/{nonempty}")
        return tr("Graphics: {state}").format(state=", ".join(summaries))

    if report_name in ("cps2_report.json", "cps1_report.json"):
        patterns = _count(report, "observed_object_patterns", report_name)
        with_variants = _count(report, "patterns_with_palette_variants", report_name)
        sprite_text = tr("Sprites: {patterns} patterns ({variants} with variants)").format(
            patterns=patterns, variants=with_variants)
        coverage = report.get("rom_tile_coverage")
        if isinstance(coverage, dict):
            observed = _count(coverage, "observed", report_name)
            nonempty = _count(coverage, "nonempty", report_name)
            sprite_text += ", " + tr("ROM tiles seen {observed}/{nonempty} ({percent}%)").format(
                observed=observed, nonempty=nonempty, percent=f"{100 * observed / max(nonempty, 1):.1f}")
        levels = report.get("levels")
        if isinstance(levels, dict) and levels:
            numbers = sorted(entry["level"] for entry in levels.values() if isinstance(entry, dict) and entry.get("level"))
            if numbers:
                sprite_text += ", " + tr("sheets per level {first}-{last}").format(first=numbers[0], last=numbers[-1])
        parts = [sprite_text]
        tilemaps = report.get("tilemaps")
        if not isinstance(tilemaps, dict):
            raise ValueError(tr("Tilemap section missing in {report}").format(report=report_name))
        layers = tilemaps.get("layers")
        if tilemaps.get("status") == "sampled" and isinstance(layers, dict):
            layer_parts = []
            for name in ("scroll1", "scroll2", "scroll3"):
                stats = layers.get(name)
                if not isinstance(stats, dict):
                    raise ValueError(tr("{key} statistics missing in {report}").format(key=name, report=report_name))
                observed = _count(stats, "elements_observed", report_name)
                shown = _count(stats, "elements_shown_nonempty", report_name)
                layer_parts.append(f"{name} {observed}/{shown}")
            parts.append("Tilemap: " + ", ".join(layer_parts))
        else:
            parts.append(tr("Tilemap: no sample"))
        validation = report.get("scene_validation")
        if isinstance(validation, dict) and validation:
            matched = screen = shots = flipped = 0
            for entry in validation.values():
                if isinstance(entry, dict) and entry.get("status") == "validated":
                    matched += _count(entry, "exact_rgb_matches", report_name)
                    screen += _count(entry, "screen_pixels", report_name)
                    shots += _count(entry, "screenshots_validated", report_name)
                if isinstance(entry, dict):
                    flipped += int(entry.get("flip_screen") or 0)
            if screen:
                parts.append(tr("Scene: {percent}% over {shots} screenshots").format(
                    percent=f"{100 * matched / screen:.2f}", shots=shots))
            else:
                parts.append(tr("Scene: cannot be validated"))
            if flipped:
                parts.append(tr("screen flipped in {count} screenshots (Flip Screen DIP switch on)").format(
                    count=flipped))
        return "; ".join(parts)

    if report_name == "megadrive_report.json":
        objects = _count(report, "observed_objects", report_name)
        planes = report.get("plane_tiles")
        tiles = sum(_count(planes, key, report_name) for key in planes) if isinstance(planes, dict) else 0
        parts = [tr("Sprites: {objects} objects, {tiles} background tiles").format(objects=objects, tiles=tiles)]
        validation = report.get("scene_validation")
        if isinstance(validation, dict) and validation:
            matched = sum(_count(e, "exact_rgb_matches", report_name) for e in validation.values())
            screen = sum(_count(e, "screen_pixels", report_name) for e in validation.values())
            shots = sum(_count(e, "screenshots_validated", report_name) for e in validation.values())
            parts.append(tr("Scene: {percent}% over {shots} screenshots").format(
                percent=f"{100 * matched / screen:.2f}", shots=shots) if screen else tr("Scene: cannot be validated"))
        return "; ".join(parts)

    if report_name == "neogeo_report.json":
        objects = _count(report, "observed_objects", report_name)
        scenery = _count(report, "scenery_columns", report_name)
        parts = [tr("Sprites: {objects} objects, {scenery} background columns").format(objects=objects, scenery=scenery)]
        coverage = report.get("rom_tile_coverage")
        if isinstance(coverage, dict):
            observed = _count(coverage, "observed", report_name)
            nonempty = _count(coverage, "nonempty", report_name)
            parts[0] += ", " + tr("ROM tiles seen {observed}/{nonempty} ({percent}%)").format(
                observed=observed, nonempty=nonempty, percent=f"{100 * observed / max(nonempty, 1):.1f}")
        levels = report.get("levels")
        if isinstance(levels, dict) and levels:
            numbers = sorted(e["level"] for e in levels.values() if isinstance(e, dict) and e.get("level"))
            if numbers:
                parts[0] += ", " + tr("sheets per level {first}-{last}").format(first=numbers[0], last=numbers[-1])
        validation = report.get("scene_validation")
        if isinstance(validation, dict) and validation:
            matched = sum(_count(e, "exact_rgb_matches", report_name) for e in validation.values())
            screen = sum(_count(e, "screen_pixels", report_name) for e in validation.values())
            shots = sum(_count(e, "screenshots_validated", report_name) for e in validation.values())
            parts.append(tr("Scene: {percent}% over {shots} screenshots").format(
                percent=f"{100 * matched / screen:.2f}", shots=shots) if screen else tr("Scene: cannot be validated"))
        return "; ".join(parts)

    raise ValueError(tr("Unknown graphics report: {report}").format(report=report_name))


def collect_graphics_result(
    graphics: str,
    output_dir: Path,
    session_names: list[str],
) -> dict[str, Any]:
    report_files = REPORTS_BY_GRAPHICS.get(graphics)
    if report_files is None:
        raise ValueError(tr("Unsupported graphics type: {graphics}").format(graphics=graphics))

    summaries = []
    for report_name in report_files:
        report_path = output_dir / report_name
        if not report_path.is_file():
            raise FileNotFoundError(tr("Graphics report not created: {path}").format(path=report_path))
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise ValueError(tr("Invalid report format: {path}").format(path=report_path))
        included = set(report_session_names(report))
        missing = sorted(set(session_names) - included)
        if missing:
            raise ValueError(tr("{report} does not include the sessions: {names}").format(
                report=report_name, names=', '.join(missing)))
        summaries.append(summarize_graphics_report(report_name, report))

    return {"reports": list(report_files), "summary": "; ".join(summaries)}


def save_graphics_attempt(
    session_paths: list[Path],
    attempt: dict[str, Any],
    previous_results: dict[str, dict[str, Any]] | None = None,
) -> None:
    for session_path in session_paths:
        state_path = session_path / PROCESSING_FILE
        if state_path.is_file():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if not isinstance(state, dict) or state.get("schema_version") != 1:
                raise ValueError(tr("Invalid processing metadata: {path}").format(path=state_path))
        else:
            state = {"schema_version": 1}

        graphics_state = state.setdefault("graphics", {})
        if not isinstance(graphics_state, dict):
            raise ValueError(tr("Invalid graphics state: {path}").format(path=state_path))
        if "last_success" not in graphics_state and previous_results:
            previous = previous_results.get(session_path.name)
            if isinstance(previous, dict):
                last_success = previous.get("last_success")
                if not isinstance(last_success, dict) and previous.get("status") in ("completed", "partial"):
                    last_success = previous
                if isinstance(last_success, dict):
                    graphics_state["last_success"] = last_success
        graphics_state["latest_attempt"] = attempt
        if attempt.get("status") == "completed":
            graphics_state["last_success"] = attempt

        temporary_path = state_path.with_name(f".{state_path.name}.{uuid4().hex}.tmp")
        try:
            temporary_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
            os.replace(temporary_path, state_path)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()


# report path -> ((mtime_ns, size), session names, summary or the error that made it): published reports can be
# very large (hundreds of MB for a long CPS-2 batch) and the session table asks for them once per session
_REPORT_DIGESTS: dict[str, tuple[tuple[int, int], list[str], str | Exception]] = {}


def _report_digest(report_path: Path, report_name: str) -> tuple[list[str], str | Exception]:
    stat = report_path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _REPORT_DIGESTS.get(str(report_path))
    if cached is not None and cached[0] == stamp:
        return cached[1], cached[2]
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if not isinstance(report, dict):
        raise ValueError(tr("Invalid report format: {path}").format(path=report_path))
    names = report_session_names(report)
    summary: str | Exception
    try:
        summary = summarize_graphics_report(report_name, report)
    except (ValueError, TypeError, KeyError) as exc:
        summary = exc
    _REPORT_DIGESTS[str(report_path)] = (stamp, names, summary)
    return names, summary


def report_sessions(report_path: Path, report_name: str) -> list[str]:
    """Session names of a published report, parsed once until the file changes."""
    return _report_digest(report_path, report_name)[0]


def report_summary(report_path: Path, report_name: str) -> str:
    """Summary of a published report, parsed once until the file changes."""
    summary = _report_digest(report_path, report_name)[1]
    if isinstance(summary, Exception):
        raise summary
    return summary


def _legacy_report_result(
    session_path: Path,
    graphics: str,
    output_dir: Path,
) -> dict[str, Any]:
    report_files = REPORTS_BY_GRAPHICS.get(graphics)
    if report_files is None:
        return {"status": "never"}

    matched_reports = []
    batch_names = []
    for report_name in report_files:
        report_path = output_dir / report_name
        if not report_path.is_file():
            continue
        names = report_sessions(report_path, report_name)
        if session_path.name not in names:
            continue
        matched_reports.append((report_name, report_summary(report_path, report_name), report_path))
        for name in names:
            if name.startswith(("osservazioni salvate:", "saved observations:")):
                continue
            if name not in batch_names:
                batch_names.append(name)

    if not matched_reports:
        return {"status": "never"}

    status = "completed" if len(matched_reports) == len(report_files) else "partial"
    latest_mtime = max(report_path.stat().st_mtime for _, _, report_path in matched_reports)
    updated_at = datetime.fromtimestamp(latest_mtime).astimezone().isoformat(timespec="minutes")
    return {
        "status": status,
        "completed_at": updated_at,
        "session_names": batch_names,
        "reports": [name for name, _, _ in matched_reports],
        "summary": "; ".join(summary for _, summary, _ in matched_reports),
        "output": str(output_dir),
    }


def load_graphics_status(
    session_path: Path,
    graphics: str,
    output_dir: Path,
) -> dict[str, Any]:
    state_path = session_path / PROCESSING_FILE
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if not isinstance(state, dict) or state.get("schema_version") != 1:
                raise ValueError(tr("Invalid processing metadata: {path}").format(path=state_path))
            graphics_state = state.get("graphics", {})
            if not isinstance(graphics_state, dict):
                raise ValueError(tr("Invalid graphics state: {path}").format(path=state_path))
            attempt = graphics_state.get("latest_attempt")
            if isinstance(attempt, dict):
                attempt["last_success"] = graphics_state.get("last_success")
                return attempt
            if graphics_state.get("last_success"):
                return graphics_state["last_success"]
        except (OSError, ValueError, TypeError) as exc:
            return {"status": "unreadable", "error": str(exc)}

    try:
        return _legacy_report_result(session_path, graphics, output_dir)
    except (OSError, ValueError, TypeError) as exc:
        return {"status": "unreadable", "error": str(exc)}
