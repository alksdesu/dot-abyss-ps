from __future__ import annotations


def ensure_nether_state(game):
    if "m_nethers" not in game.catalog.tables:
        return
    from .gameplay_nether_state import ensure_all

    ensure_all(game)
