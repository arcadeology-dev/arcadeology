import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import unittest

import numpy as np

from pysg import audio


class RemoveDcTests(unittest.TestCase):
    def test_constant_rest_level_becomes_zero(self):
        rest = np.full((48000, 2), 251.0, dtype=np.float32)
        rest[1000:1100, 0] += 5000          # a short sound on the left channel
        fixed = audio.remove_dc(rest)
        self.assertEqual(float(np.abs(fixed[2000:]).max()), 0.0)
        self.assertEqual(audio.sound_bounds(fixed, 48000)[0], 1000 - 480)
        self.assertEqual(audio.sound_bounds(audio.remove_dc(np.full((48000, 1), 251.0, np.float32)), 48000), None)

    def test_recordings_resting_at_zero_are_untouched(self):
        signal = np.zeros((4800, 2), dtype=np.float32)
        signal[100:200] = 30.0
        self.assertIs(audio.remove_dc(signal), signal)


if __name__ == "__main__":
    unittest.main()
