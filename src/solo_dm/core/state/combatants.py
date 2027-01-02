"""Read helpers that treat party members and creatures alike."""

from solo_dm.core.state.models import CreatureState, GameState


def is_party_member(state: GameState, combatant_id: str) -> bool:
    return combatant_id in state.party


def hp_of(state: GameState, combatant_id: str) -> int:
    if is_party_member(state, combatant_id):
        return state.party[combatant_id].hp
    return state.creatures[combatant_id].hp


def armor_class_of(state: GameState, combatant_id: str) -> int:
    if is_party_member(state, combatant_id):
        return state.party[combatant_id].armor_class
    return state.creatures[combatant_id].armor_class


def is_up(state: GameState, combatant_id: str) -> bool:
    """Still able to act: a conscious party member, or a creature that still fights."""
    if is_party_member(state, combatant_id):
        return not state.party[combatant_id].defeated
    return _fights(state, state.creatures[combatant_id])


def _fights(state: GameState, c: CreatureState) -> bool:
    return c.alive and c.attitude == "hostile" and c.location == state.party_location


def hostiles_present(state: GameState) -> list[CreatureState]:
    return [c for c in state.creatures.values() if _fights(state, c)]


def carried_by(state: GameState, creature_id: str) -> list[str]:
    return [i for i, holder in state.items_carried.items() if holder == creature_id]


def in_reach(state: GameState, creature_id: str) -> bool:
    """Of a sword. No grid: a creature is among the party or at a distance from it."""
    return creature_id not in state.at_a_distance
