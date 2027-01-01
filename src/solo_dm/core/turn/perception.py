"""Noticing hidden things (M2.5): passive Perception on entering a location.
An active search is the "search" action in resolve.py."""

from solo_dm.core.adventure.schema import Adventure
from solo_dm.core.rules.rules_checks import passive_perception
from solo_dm.core.state.events import HiddenFound
from solo_dm.core.state.models import Character, GameState


def sharpest(state: GameState) -> Character | None:
    """The party member still standing with the best passive Perception."""
    return max((m for m in state.party.values() if not m.defeated),
               key=passive_perception, default=None)


def notice_on_entering(
    state: GameState, adventure: Adventure, location_id: str
) -> list[HiddenFound]:
    """The party member with the best passive Perception notices every unfound
    hidden thing here whose DC it meets. No dice: passive scores are fixed."""
    best = sharpest(state)
    if best is None:
        return []
    score = passive_perception(best)
    return [
        HiddenFound(actor_id=best.character_id, target_id=thing_id, method="passive")
        for thing_id, dc in adventure.hidden_in(location_id)
        if thing_id in state.hidden_unfound and score >= dc
    ]
