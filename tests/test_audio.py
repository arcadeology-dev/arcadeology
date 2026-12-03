import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from pysg.audio import process, read_wav, write_wav


def _write(path: Path, samples: np.ndarray, rate: int = 8000):
    write_wav(path, samples, rate)


class AudioProcessingTests(unittest.TestCase):
    def test_stereo_recordings_stay_stereo_and_keep_the_channel_balance(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            raw, out = Path(temp_dir) / "raw", Path(temp_dir) / "out"
            raw.mkdir()
            rate = 8000
            tone = (8000 * np.sin(np.arange(rate) * 2 * np.pi * 440 / rate)).astype(np.float32)
            silence = np.zeros(rate // 2, dtype=np.float32)
            left = np.concatenate([silence, tone, silence])
            stereo = np.stack([left, left * 0.25], axis=1)
            _write(raw / "sfx_001_test.wav", stereo, rate)

            report = process(raw, out)

            data, out_rate = read_wav(out / "sfx_001_test.wav")
            self.assertEqual(out_rate, rate)
            self.assertEqual(data.shape[1], 2)
            self.assertEqual(report["tracks"]["sfx_001_test.wav"]["channels"], 2)
            self.assertLess(len(data), len(left))                     # leading/trailing silence trimmed
            ratio = np.abs(data[:, 1]).max() / np.abs(data[:, 0]).max()
            self.assertAlmostEqual(ratio, 0.25, places=2)

    def test_mono_recordings_stay_mono(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            raw, out = Path(temp_dir) / "raw", Path(temp_dir) / "out"
            raw.mkdir()
            tone = (5000 * np.sin(np.arange(4000) / 3)).astype(np.float32)
            _write(raw / "sfx_002_mono.wav", tone[:, None])

            process(raw, out)

            with wave.open(str(out / "sfx_002_mono.wav")) as result:
                self.assertEqual(result.getnchannels(), 1)


class LoopMultipleTests(unittest.TestCase):
    def test_a_multiple_of_a_truly_periodic_loop_is_reduced_to_the_loop(self):
        from pysg.audio import shortest_periodic_lag

        rng = np.random.default_rng(1)
        period = 200
        unit = rng.random((period, 48))
        spectrum = np.tile(unit, (9, 1)) + 0.01 * rng.random((period * 9, 48))

        self.assertEqual(shortest_periodic_lag(spectrum, 3 * period, 100, 120), period)

    def test_a_phrase_repeated_inside_a_longer_loop_keeps_the_long_loop(self):
        from pysg.audio import shortest_periodic_lag

        rng = np.random.default_rng(2)
        phrase = rng.random((100, 48))
        loop = np.concatenate([phrase, rng.random((100, 48)), phrase, rng.random((300, 48))])  # 600 windows
        spectrum = np.tile(loop, (4, 1)) + 0.01 * rng.random((2400, 48))

        self.assertEqual(shortest_periodic_lag(spectrum, 600, 100, 120), 600)


if __name__ == "__main__":
    unittest.main()
