"""apply_event: the one pure function that turns an event into a new state."""

from collections.abc import Iterable

from solo_dm.core.state.combatants import hp_of
from solo_dm.core.state.events import (
    AdventureLost,
    AdventureWon,
    AttackRolled,
    AttitudeChanged,
    BodySearched,
    ChallengeFailed,
    CharacterDefeated,
    CheckRolled,
    CoinsSpent,
    CoinsTaken,
    CombatEnded,
    CombatStarted,
    ConditionGained,
    CreatureDied,
    CreatureDrawn,
    CreatureFled,
    CreatureNamed,
    CreatureSurrendered,
    DamageDealt,
    DistanceChanged,
    DoorUnlocked,
    Event,
    GuardianRescued,
    HazardSprung,
    Healed,
    HiddenFound,
    ItemTaken,
    ItemUsed,
    LocationDiscovered,
    MovedTo,
    QuestFlagSet,
    SavingThrowRolled,
    TurnStarted,
    UnforeseenTried,
    WeaponWielded,
)
from solo_dm.core.state.models import AWAY, GameState


def apply_event(state: GameState, event: Event) -> GameState:
    match event:
        case CheckRolled(ends_condition=str()) | SavingThrowRolled(ends_condition=str()):
            return _end_condition(state, event)
        case AttackRolled(actor_id=actor_id, target_id=target_id):
            if event.ends_condition is not None:
                state = _end_condition(state, event)
            seen = tuple(c for c in state.unseen if c not in (actor_id, target_id))
            fighting = {**state.fighting, actor_id: target_id} if (
                actor_id in state.creatures) else state.fighting
            return state.model_copy(update={"unseen": seen, "fighting": fighting})
        case DistanceChanged(target_id=target_id, in_reach=in_reach):
            far = tuple(c for c in state.at_a_distance if c != target_id)
            return state.model_copy(
                update={"at_a_distance": far if in_reach else (*far, target_id)})
        case CreatureDrawn(actor_id=actor_id, target_id=target_id):
            return state.model_copy(update={"fighting": {**state.fighting, target_id: actor_id}})
        case CreatureFled(actor_id=actor_id, item_ids=item_ids):
            state = _drop(state, item_ids)
            return _update_combatant(state, actor_id, location=AWAY)
        case CreatureSurrendered(actor_id=actor_id, item_ids=item_ids):
            state = _drop(state, item_ids)
            return _update_combatant(state, actor_id, surrendered=True, attitude="indifferent")
        case ConditionGained(target_id=target_id, condition=condition):
            member = state.party[target_id]
            return _update_combatant(state, target_id, conditions=(*member.conditions, condition))
        case DamageDealt(target_id=target_id, amount=amount):
            return _update_combatant(state, target_id, hp=max(0, hp_of(state, target_id) - amount))
        case GuardianRescued(target_id=target_id):
            state = _update_combatant(state, target_id, hp=state.party[target_id].max_hp)
            return state.model_copy(update={"rescues_left": state.rescues_left - 1})
        case Healed(target_id=target_id, amount=amount):
            return _update_combatant(state, target_id, hp=hp_of(state, target_id) + amount)
        case CreatureDied(target_id=target_id):
            return _update_combatant(state, target_id, alive=False)
        case CharacterDefeated(target_id=target_id):
            return _update_combatant(state, target_id, defeated=True)
        case CombatStarted(turn_order=turn_order):
            return state.model_copy(
                update={"in_combat": True, "turn_order": tuple(turn_order), "combat_round": 1,
                        "at_a_distance": tuple(event.at_a_distance),
                        "unseen": tuple(event.ambushers)}
            )
        case TurnStarted(turn_index=turn_index, combat_round=combat_round):
            return state.model_copy(
                update={"active_turn_index": turn_index, "combat_round": combat_round}
            )
        case CombatEnded():
            return state.model_copy(
                update={"in_combat": False, "turn_order": (), "active_turn_index": 0,
                        "combat_round": 0, "at_a_distance": (), "unseen": (), "fighting": {}}
            )
        case AdventureLost():
            return state.model_copy(update={"outcome": "lost"})
        case MovedTo(location_id=location_id):
            return state.model_copy(update={"party_location": location_id})
        case LocationDiscovered(location_id=location_id):
            discovered = (*state.discovered_locations, location_id)
            return state.model_copy(update={"discovered_locations": discovered})
        case DoorUnlocked(exit_id=exit_id, other_side=other_side):
            locked = tuple(e for e in state.locked_exits if e not in (exit_id, other_side))
            return state.model_copy(update={"locked_exits": locked})
        case ItemTaken(actor_id=actor_id, item_id=item_id, weapon=weapon):
            floor = {i: loc for i, loc in state.items_on_floor.items() if i != item_id}
            holder = state.party[actor_id]
            if weapon is not None:
                state = _update_combatant(state, actor_id, weapons=(*holder.weapons, weapon))
            else:
                state = _update_combatant(state, actor_id, inventory=(*holder.inventory, item_id))
            return state.model_copy(update={"items_on_floor": floor})
        case WeaponWielded(actor_id=actor_id, weapon_id=weapon_id):
            return _update_combatant(state, actor_id, wielded=weapon_id)
        case CoinsTaken(actor_id=actor_id, item_id=item_id, coins=coins):
            floor = {i: loc for i, loc in state.items_on_floor.items() if i != item_id}
            purse = state.party[actor_id].coins.plus(coins)
            return _update_combatant(state, actor_id, coins=purse).model_copy(
                update={"items_on_floor": floor})
        case CoinsSpent(actor_id=actor_id, coins=coins):
            purse = state.party[actor_id].coins.minus(coins)
            return _update_combatant(state, actor_id, coins=purse)
        case HiddenFound(target_id=target_id):
            unfound = tuple(i for i in state.hidden_unfound if i != target_id)
            return state.model_copy(update={"hidden_unfound": unfound})
        case BodySearched(item_ids=item_ids):
            return _drop(state, item_ids)
        case ItemUsed(actor_id=actor_id, item_id=item_id, used_up=True):
            kept = tuple(i for i in state.party[actor_id].inventory if i != item_id)
            return _update_combatant(state, actor_id, inventory=kept)
        case HazardSprung(hazard_id=hazard_id):
            return state.model_copy(update={
                "sprung_hazards": (*state.sprung_hazards, hazard_id),
                # Everyone knows where it is now: nothing left for a search to find.
                "hidden_unfound": tuple(i for i in state.hidden_unfound if i != hazard_id)})
        case ChallengeFailed(challenge_id=challenge_id):
            failed = (*state.failed_challenges, challenge_id)
            return state.model_copy(update={"failed_challenges": failed})
        case UnforeseenTried(challenge_id=challenge_id):
            tried = (*state.unforeseen_tried, challenge_id)
            return state.model_copy(update={"unforeseen_tried": tried})
        case QuestFlagSet(flag=flag):
            return state.model_copy(update={"quest_flags": (*state.quest_flags, flag)})
        case AttitudeChanged(target_id=target_id, attitude=attitude):
            return _update_combatant(state, target_id, attitude=attitude)
        case CreatureNamed(target_id=target_id, name=name):
            return _update_combatant(state, target_id, name=name, named=True)
        case AdventureWon():
            return state.model_copy(update={"outcome": "won"})
        case _:
            return state


def apply_events(state: GameState, events: Iterable[Event]) -> GameState:
    for event in events:
        state = apply_event(state, event)
    return state


def _end_condition(state: GameState, event) -> GameState:
    kept = tuple(c for c in state.party[event.actor_id].conditions if c != event.ends_condition)
    return _update_combatant(state, event.actor_id, conditions=kept)


def _drop(state: GameState, item_ids: list[str]) -> GameState:
    """What a creature carried now lies where the party is."""
    carried = {i: c for i, c in state.items_carried.items() if i not in item_ids}
    floor = {**state.items_on_floor, **{i: state.party_location for i in item_ids}}
    return state.model_copy(update={"items_carried": carried, "items_on_floor": floor})


def _update_combatant(state: GameState, combatant_id: str, **changes) -> GameState:
    if combatant_id in state.party:
        member = state.party[combatant_id].model_copy(update=changes)
        return state.model_copy(update={"party": {**state.party, combatant_id: member}})
    creature = state.creatures[combatant_id].model_copy(update=changes)
    return state.model_copy(update={"creatures": {**state.creatures, combatant_id: creature}})
