import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from pysg import app, power


def write_wav(path: Path, seconds: float, channels: int = 2, rate: int = 48000) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\0\0" * channels * int(rate * seconds))


class PowerTests(unittest.TestCase):
    def test_slowed_on_battery_or_battery_saver(self):
        self.assertFalse(power.slowed(None))
        self.assertFalse(power.slowed(power.PowerState(on_battery=False, saver=False)))
        self.assertTrue(power.slowed(power.PowerState(on_battery=True, saver=False)))
        self.assertTrue(power.slowed(power.PowerState(on_battery=False, saver=True)))

    def test_power_state_is_read_or_unknown(self):
        state = power.real_power_state()           # tests/environment.py replaces power_state with "on mains"
        self.assertTrue(state is None or isinstance(state, power.PowerState))

    def test_wav_speed(self):
        # ten seconds of stereo 48 kHz recorded in one second = 10x
        self.assertAlmostEqual(power.wav_speed(44, 44 + 10 * 48000 * 4, 1.0, 2, 48000), 10.0)
        self.assertIsNone(power.wav_speed(100, 50, 1.0, 2, 48000))
        self.assertIsNone(power.wav_speed(0, 100, 0, 2, 48000))

    def test_messages(self):
        self.assertIn("a batteria", app.power_message(power.PowerState(on_battery=True, saver=False)))
        self.assertIn("risparmio batteria", app.power_message(power.PowerState(on_battery=False, saver=True)))


class WavSpeedMeterTests(unittest.TestCase):
    def test_speed_from_the_growth_of_the_newest_wav(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "music_000.wav"
            write_wav(path, 1.0, channels=1, rate=22050)
            self.assertEqual(app.wav_format(path), (1, 22050))
            meter = app.WavSpeedMeter(Path(folder))
            self.assertIsNone(meter.update(now=100.0))          # first sample
            write_wav(path, 31.0, channels=1, rate=22050)       # 30 s more in 3 s
            self.assertIsNone(meter.update(now=101.0))          # window not over yet
            self.assertEqual(meter.update(now=103.0), 10.0)

    def test_header_not_written_yet_means_mame_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sfx_001.wav"
            path.write_bytes(b"")
            self.assertEqual(app.wav_format(path), (2, 48000))


if __name__ == "__main__":
    unittest.main()
