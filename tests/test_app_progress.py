import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import os
import sys
import tempfile
import unittest
from pathlib import Path

from pysg.app import parse_soundtest_completion, run_process


class AudioProgressTests(unittest.TestCase):
    def test_completed_soundtest_track_is_parsed(self):
        self.assertEqual(
            parse_soundtest_completion(
                "traccia 3 codice 34 -> music_034_Coin.wav: 45,0 s registrati"
            ),
            (3, "music_034_Coin.wav"),
        )

    def test_non_completion_log_line_is_ignored(self):
        self.assertIsNone(parse_soundtest_completion("tracce: 125, fps 59.186, early=false"))

    def test_running_process_reports_completed_tracks_from_log(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "soundtest_log.txt"
            progress = []
            script = (
                "import pathlib,sys,time;"
                "time.sleep(0.2);"
                "pathlib.Path(sys.argv[1]).write_text("
                "'traccia 1 codice 64 -> music_064_Attract_Mode.wav: 22,0 s registrati\\n',"
                "encoding='utf-8');"
                "time.sleep(0.7)"
            )

            run_process(
                [sys.executable, "-c", script, str(log_path)],
                Path(temp_dir),
                lambda _line: None,
                audio_log=log_path,
                audio_total=1,
                progress=lambda done, total, name: progress.append((done, total, name)),
            )

            self.assertEqual(progress, [(1, 1, "Tracce audio · music_064_Attract_Mode.wav")])

    def test_run_process_can_capture_output_with_a_private_environment(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_lines = []
            log_lines = []
            environment = os.environ.copy()
            environment["SG_PROBE_TEST"] = "probe-value"

            run_process(
                [
                    sys.executable,
                    "-c",
                    "import os; print(os.environ['SG_PROBE_TEST'])",
                ],
                Path(temp_dir),
                log_lines.append,
                output_lines=output_lines,
                log_output=False,
                env=environment,
            )

            self.assertEqual(output_lines, ["probe-value"])
            self.assertEqual(len(log_lines), 1)


if __name__ == "__main__":
    unittest.main()
