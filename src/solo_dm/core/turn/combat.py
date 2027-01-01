"""Combat rounds (plan 3.5.1): initiative, creature turns, start and end.

Creatures act by fixed Python rules (plan 8.1), so the same state and dice give
the same result: a creature stays on the party member it is fighting, and its
behaviours say whether it shoots, ambushes, flees or surrenders. Without any it
closes in and fights to the death. No grid: a creature is in reach of the party or
at a distance, one move away, so whoever closes in strikes in the same turn."""

from solo_dm.core.ports import DicePort
from solo_dm.core.rules.rules_attacks import character_attack, resolve_attack
from solo_dm.core.rules.rules_checks import passive_perception
from solo_dm.core.rules.rules_d20 import roll_d20
from solo_dm.core.state.apply import apply_events
from solo_dm.core.state.combatants import (
    carried_by,
    hostiles_present,
    in_reach,
    is_party_member,
    is_up,
)
from solo_dm.core.state.events import (
    AdventureLost,
    CombatEnded,
    CombatStarted,
    CreatureFled,
    CreatureSurrendered,
    DistanceChanged,
    Event,
    InitiativeRoll,
    TurnStarted,
)
from solo_dm.core.state.models import AttackProfile, CreatureState, GameState
from solo_dm.core.turn.perception import sharpest


def should_start_combat(state: GameState) -> bool:
    return not state.in_combat and bool(hostiles_present(state))


def active_combatant(state: GameState) -> str | None:
    if not state.in_combat:
        return None
    return state.turn_order[state.active_turn_index]


def start_combat(state: GameState, dice: DicePort, party_strikes: bool = False) -> list[Event]:
    """Roll initiative and run every creature turn before the first party turn. When
    the party strikes first nobody lies in wait, and everyone stands close by."""
    foes = [] if party_strikes else hostiles_present(state)
    ambushers = _ambushers(state, foes)
    rolls = [_initiative(state, combatant_id, dice, surprised=bool(ambushers))
             for combatant_id in _combatants(state)]
    order = sorted(range(len(rolls)), key=lambda i: (-rolls[i].total, -rolls[i].bonus, i))
    events: list[Event] = [
        CombatStarted(initiative=rolls, turn_order=[rolls[i].combatant_id for i in order],
                      at_a_distance=[c.creature_id for c in foes if _shoots(c)],
                      ambushers=ambushers)
    ]
    state = apply_events(state, events)
    first = TurnStarted(actor_id=state.turn_order[0], turn_index=0, combat_round=1)
    events.append(first)
    return events + _run_creature_turns(apply_events(state, [first]), dice)


def _advance(state: GameState, dice: DicePort) -> list[Event]:
    ending = _combat_end(state)
    if ending:
        return ending
    turn = _next_turn(state)
    return [turn] + _run_creature_turns(apply_events(state, [turn]), dice)


def _combat_end(state: GameState) -> list[Event]:
    if not any(is_up(state, cid) for cid in state.party):
        return [
            CombatEnded(reason="party_defeated"),
            AdventureLost(reason="every party member was defeated"),
        ]
    if not hostiles_present(state):
        return [CombatEnded(reason="hostiles_defeated")]
    return []


def end_party_turn(state: GameState, dice: DicePort) -> list[Event]:
    """Close the active party member's turn: end combat or move on, running the
    creature turns that come before the next party member."""
    return _advance(state, dice)


def _combatants(state: GameState) -> list[str]:
    party = [cid for cid in state.party if is_up(state, cid)]
    return party + [c.creature_id for c in hostiles_present(state)]


def _ambushers(state: GameState, foes: list[CreatureState]) -> list[str]:
    """Who lies in wait, and hides better than the sharpest of the party sees."""
    watcher = sharpest(state)
    return [c.creature_id for c in foes if "ambushes" in c.behaviours
            and watcher is not None and 10 + c.stealth > passive_perception(watcher)]


def _initiative(state: GameState, combatant_id: str, dice: DicePort, surprised: bool
                ) -> InitiativeRoll:
    """A surprised party rolls with disadvantage (SRD 5.2)."""
    if is_party_member(state, combatant_id):
        bonus = state.party[combatant_id].abilities.modifier("DEX")
    else:
        bonus, surprised = state.creatures[combatant_id].initiative_bonus, False
    d20, rolls, _ = roll_d20(dice, disadvantage=surprised)
    return InitiativeRoll(combatant_id=combatant_id, d20=d20, bonus=bonus, total=d20 + bonus,
                          d20_rolls=rolls)


def _run_creature_turns(state: GameState, dice: DicePort) -> list[Event]:
    """From the active combatant on, let creatures act until a party member is up."""
    events: list[Event] = []
    while state.in_combat and not is_party_member(state, active_combatant(state)):
        turn = _creature_turn(state, state.creatures[active_combatant(state)], dice)
        state = apply_events(state, turn)
        after = _combat_end(state) or [_next_turn(state)]
        state = apply_events(state, after)
        events += turn + after
    return events


def _creature_turn(state: GameState, creature: CreatureState, dice: DicePort) -> list[Event]:
    me = creature.creature_id
    if creature.badly_hurt:
        gives_up = next((b for b in creature.behaviours if b in ("flees", "surrenders")), None)
        if gives_up == "flees":
            return _flee(state, creature, dice)
        if gives_up == "surrenders" and not creature.surrendered:
            return [CreatureSurrendered(actor_id=me, item_ids=carried_by(state, me))]
    attack, near = _choose_attack(state, creature)
    events: list[Event] = []
    if near != in_reach(state, me):
        events.append(DistanceChanged(actor_id=me, target_id=me, in_reach=near))
    target = _target(state, me, dice)
    return events + resolve_attack(apply_events(state, events), me, target, attack, dice)


def _shoots(creature: CreatureState) -> bool:
    """It keeps its distance: it has a ranged attack, and likes it better or has no other."""
    return creature.attack(ranged=True) is not None and (
        "shoots" in creature.behaviours or creature.attack(ranged=False) is None)


def _choose_attack(state: GameState, creature: CreatureState) -> tuple[AttackProfile, bool]:
    """(the attack, whether it is made in reach). A shooter caught in reach slips away
    first if it can do so unpunished, and else draws its other weapon."""
    melee = creature.attack(ranged=False)
    near = in_reach(state, creature.creature_id)
    if not _shoots(creature):
        return melee, True
    if near and "nimble_escape" in creature.traits:
        near = False
    return (melee if near and melee else creature.attack(ranged=True)), near


def _target(state: GameState, creature_id: str, dice: DicePort) -> str:
    """Whom it is fighting already, while that one stands; else a random other."""
    standing = sorted(cid for cid in state.party if is_up(state, cid))
    if state.fighting.get(creature_id) in standing:
        return state.fighting[creature_id]
    if len(standing) == 1:
        return standing[0]
    return standing[dice.roll(f"1d{len(standing)}").rolls[0] - 1]


def _flee(state: GameState, creature: CreatureState, dice: DicePort) -> list[Event]:
    """Out of reach it just goes; else everyone with a blade in hand strikes at it
    (an opportunity attack), unless it is nimble."""
    me = creature.creature_id
    events: list[Event] = []
    if in_reach(state, me) and "nimble_escape" not in creature.traits:
        for member in state.party.values():
            attack = character_attack(member)
            if member.defeated or attack.ranged:
                continue
            strike = resolve_attack(state, member.character_id, me, attack, dice, opportunity=True)
            events += strike
            state = apply_events(state, strike)
            if not state.creatures[me].alive:
                return events
    return [*events, CreatureFled(actor_id=me, name=creature.name,
                                  item_ids=carried_by(state, me))]


def _next_turn(state: GameState) -> TurnStarted:
    index, combat_round = state.active_turn_index, state.combat_round
    while True:
        index += 1
        if index == len(state.turn_order):
            index, combat_round = 0, combat_round + 1
        combatant_id = state.turn_order[index]
        if is_up(state, combatant_id):
            return TurnStarted(actor_id=combatant_id, turn_index=index, combat_round=combat_round)
