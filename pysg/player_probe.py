"""The player inputs and addresses used by the move probe (pysg moveset).

The family's probe.player data drives a player (coin, Start, keys, moves); the game profile (or player.json) gives
where the player is in RAM. Metal Slug: x 0x100462, y 0x100464, in the player's object (0x100400...).
"""
from __future__ import annotations


def player_config(player_cfg: dict, probe_cfg: dict, player: int = 1) -> dict:
    """The probe inputs of one player: the family's probe.player data (player 1: the family's coin and Start) with,
    for player 2, its `p2` coin, Start, intro skip, keys and partner inputs (player 1 in the game too) on top."""
    config = {**player_cfg, "coin": probe_cfg.get("coin"), "start": probe_cfg.get("start")}
    config.pop("p2", None)
    if player == 2:
        p2 = player_cfg.get("p2")
        if not p2:
            raise ValueError("the family has no player 2 inputs (probe.player.p2)")
        config.update(p2)
    return config


def player_addresses(player: dict | None, number: int = 1) -> dict:
    """The addresses of player `number` in a profile's `player` (player 2 under "p2")."""
    player = player or {}
    if number == 2:
        return dict(player.get("p2") or {})
    return {key: value for key, value in player.items() if key != "p2"}
