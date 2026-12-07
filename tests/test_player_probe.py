import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)

import unittest

from pysg import player_probe


class SecondPlayerTests(unittest.TestCase):
    PLAYER = {"moveset": "idle:240", "keys": {"right": ":IN|P1 Right"},
              "p2": {"coin": ":IN|Coin 2", "start": ":IN|2 Players Start", "players": "1,2",
                     "partner_follow": {"right": ":IN|P1 Right"}, "keys": {"right": ":IN|P2 Right"}}}
    PROBE = {"coin": ":IN|Coin 1", "start": ":IN|1 Player Start", "player": PLAYER}

    def test_player_two_inputs_on_top_of_the_family(self):
        one = player_probe.player_config(self.PLAYER, self.PROBE, 1)
        self.assertEqual((one["coin"], one["keys"]["right"]), (":IN|Coin 1", ":IN|P1 Right"))
        self.assertNotIn("p2", one)
        two = player_probe.player_config(self.PLAYER, self.PROBE, 2)
        self.assertEqual((two["coin"], two["start"], two["players"]), (":IN|Coin 2", ":IN|2 Players Start", "1,2"))
        self.assertEqual(two["keys"]["right"], ":IN|P2 Right")
        self.assertEqual(two["moveset"], "idle:240")                                  # the moves are shared
        with self.assertRaises(ValueError):
            player_probe.player_config({"moveset": "idle:240"}, self.PROBE, 2)

    def test_addresses_of_each_player(self):
        player = {"x": "0x100462", "y": "0x100464", "p2": {"x": "0x100502"}}
        self.assertEqual(player_probe.player_addresses(player, 1), {"x": "0x100462", "y": "0x100464"})
        self.assertEqual(player_probe.player_addresses(player, 2), {"x": "0x100502"})
        self.assertEqual(player_probe.player_addresses(None, 2), {})


if __name__ == "__main__":
    unittest.main()
