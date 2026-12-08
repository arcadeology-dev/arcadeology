import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import os
import tempfile
import unittest
from pathlib import Path

from pysg.session_processing import (
    collect_graphics_result,
    load_graphics_status,
    save_graphics_attempt,
    summarize_graphics_report,
)


class SessionProcessingTests(unittest.TestCase):
    def test_graphics_reports_have_human_readable_summaries(self):
        summary = summarize_graphics_report("sprites_report.json", {
            "conteggi": {"osservato": 10, "statico": 2, "manual": 1, "sconosciuto": 3},
        })
        self.assertEqual(summary, "Sprite: 10 osservati, 2 statici, 1 manuali, 3 ignoti")

        summary = summarize_graphics_report("88games_report.json", {
            "assets": {
                "sprites": {"observed": 8, "nonempty": 80},
                "tile_fix": {"observed": 7, "nonempty": 70},
                "tile_a": {"observed": 6, "nonempty": 60},
                "tile_b": {"observed": 5, "nonempty": 50},
                "zoom": {"observed": 4, "nonempty": 40},
            },
        })
        self.assertEqual(summary, "Grafica: sprite 8/80, FIX 7/70, tile A 6/60, tile B 5/50, zoom 4/40")

    def test_cps2_report_summary_lists_sprites_tilemaps_and_scene_validation(self):
        layers = {
            name: {"elements_observed": observed, "elements_shown_nonempty": shown}
            for name, observed, shown in (("scroll1", 1, 10), ("scroll2", 2, 20), ("scroll3", 3, 30))
        }
        report = {
            "observed_object_patterns": 12,
            "patterns_with_palette_variants": 4,
            "tilemaps": {"status": "sampled", "layers": layers},
            "scene_validation": {
                "a": {"status": "validated", "exact_rgb_matches": 75, "screen_pixels": 100, "screenshots_validated": 2},
                "b": {"status": "validated", "exact_rgb_matches": 100, "screen_pixels": 100, "screenshots_validated": 1},
                "c": {"status": "unavailable", "reason": "no_gfxram_samples"},
            },
        }

        summary = summarize_graphics_report("cps2_report.json", report)

        self.assertEqual(
            summary,
            "Sprite: 12 pattern (4 con varianti); Tilemap: scroll1 1/10, scroll2 2/20, scroll3 3/30; "
            "Scena: 87.50% su 3 schermate",
        )
        report["rom_tile_coverage"] = {"observed": 40, "nonempty": 1000, "pct": 4.0}
        self.assertTrue(
            summarize_graphics_report("cps2_report.json", report).startswith(
                "Sprite: 12 pattern (4 con varianti), tile ROM visti 40/1000 (4.0%); "
            )
        )
        del report["rom_tile_coverage"]
        report["tilemaps"] = {"status": "no_gfxram_samples", "layers": {}}
        report["scene_validation"] = {"c": {"status": "unavailable"}}
        self.assertEqual(
            summarize_graphics_report("cps2_report.json", report),
            "Sprite: 12 pattern (4 con varianti); Tilemap: nessun campione; Scena: non validabile",
        )

    def test_collect_graphics_result_requires_session_in_each_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir)
            (output / "sprites_report.json").write_text(json.dumps({
                "sessioni": [{"sessione": "gng_spawn1"}],
                "conteggi": {"osservato": 10, "statico": 0, "manual": 0, "sconosciuto": 2},
            }), encoding="utf-8")
            (output / "tilemaps_report.json").write_text(json.dumps({
                "sessioni": [{"sessione": "gng_spawn1"}],
                "chars": {"visti": 2, "non_vuoti": 4, "copertura_pct": 50.0},
                "tiles": {"visti": 3, "non_vuoti": 6, "copertura_pct": 50.0},
            }), encoding="utf-8")

            result = collect_graphics_result("m4", output, ["gng_spawn1"])

            self.assertEqual(result["reports"], ["sprites_report.json", "tilemaps_report.json"])
            self.assertIn("Sprite: 10 osservati", result["summary"])
            self.assertIn("Tilemap: caratteri 2/4", result["summary"])

    def test_legacy_reports_mark_sessions_as_complete_or_partial(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            session = root / "gng_spawn5"
            output = root / "output"
            session.mkdir()
            output.mkdir()
            (output / "sprites_report.json").write_text(json.dumps({
                "sessioni": [{"sessione": "gng_spawn5"}, {"sessione": "gng_spawn4"}],
                "conteggi": {"osservato": 10, "statico": 0, "manual": 0, "sconosciuto": 2},
            }), encoding="utf-8")

            result = load_graphics_status(session, "m4", output)

            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["session_names"], ["gng_spawn5", "gng_spawn4"])
            self.assertIn("Sprite: 10 osservati", result["summary"])

    def test_legacy_report_is_parsed_once_until_it_changes(self):
        from unittest.mock import patch
        from pysg import session_processing

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "output"
            output.mkdir()
            sessions = [root / name for name in ("gng_a", "gng_b", "gng_c")]
            for session in sessions:
                session.mkdir()
            report = output / "sprites_report.json"
            report.write_text(json.dumps({
                "sessioni": [{"sessione": "gng_a"}, {"sessione": "gng_b"}],
                "conteggi": {"osservato": 10, "statico": 0, "manual": 0, "sconosciuto": 2},
            }), encoding="utf-8")

            with patch.object(session_processing.json, "loads", wraps=json.loads) as loads:
                results = [load_graphics_status(session, "m4", output) for session in sessions]
                self.assertEqual(loads.call_count, 1)
                self.assertEqual([r["status"] for r in results], ["partial", "partial", "never"])

                report.write_text(json.dumps({
                    "sessioni": [{"sessione": "gng_c"}],
                    "conteggi": {"osservato": 11, "statico": 0, "manual": 0, "sconosciuto": 1},
                }), encoding="utf-8")
                os.utime(report, ns=(report.stat().st_atime_ns, report.stat().st_mtime_ns + 10**9))
                result = load_graphics_status(sessions[2], "m4", output)
                self.assertEqual(loads.call_count, 2)
                self.assertEqual(result["status"], "partial")
                self.assertIn("Sprite: 11 osservati", result["summary"])

    def test_failed_attempt_keeps_previous_successful_result(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            session = Path(temp_dir) / "gng_spawn1"
            session.mkdir()
            batch = [session]
            save_graphics_attempt(batch, {
                "status": "completed",
                "completed_at": "2026-11-25T18:00:00+01:00",
                "session_names": ["gng_spawn1"],
                "summary": "Sprite: 10 osservati",
            })
            save_graphics_attempt(batch, {
                "status": "failed",
                "completed_at": "2026-11-25T18:10:00+01:00",
                "session_names": ["gng_spawn1"],
                "error": "test failure",
            })

            result = load_graphics_status(session, "m4", Path(temp_dir) / "missing")

            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["last_success"]["summary"], "Sprite: 10 osservati")

    def test_in_progress_attempt_preserves_legacy_report_result(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            session = root / "gng_spawn5"
            output = root / "output"
            session.mkdir()
            output.mkdir()
            (output / "sprites_report.json").write_text(json.dumps({
                "sessioni": [{"sessione": "gng_spawn5"}],
                "conteggi": {"osservato": 10, "statico": 0, "manual": 0, "sconosciuto": 2},
            }), encoding="utf-8")
            previous = load_graphics_status(session, "m4", output)

            save_graphics_attempt(
                [session],
                {"status": "in_progress", "session_names": ["gng_spawn5"]},
                {"gng_spawn5": previous},
            )
            save_graphics_attempt(
                [session],
                {"status": "failed", "error": "test failure"},
            )

            result = load_graphics_status(session, "m4", output)

            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["last_success"]["summary"], previous["summary"])


if __name__ == "__main__":
    unittest.main()
