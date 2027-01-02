"""Attack rolls vs AC, damage and dropping to 0 HP (SRD 5.2).

A natural 20 always hits and is a critical hit (damage dice rolled twice);
a natural 1 always misses. A creature at 0 HP dies; a character at 0 HP is
defeated (plan section 2: no death saves in v1)."""

from solo_dm.core.ports import DicePort
from solo_dm.core.rules.dice_expression import parse_dice
from solo_dm.core.rules.rules_d20 import character_d20, roll_d20
from solo_dm.core.rules.rules_defeat import dropped_to_zero
from solo_dm.core.state.apply import apply_events
from solo_dm.core.state.combatants import (
    armor_class_of,
    hostiles_present,
    hp_of,
    in_reach,
    is_party_member,
)
from solo_dm.core.state.events import AttackRolled, DamageDealt, DistanceChanged, Event
from solo_dm.core.state.models import AttackProfile, Character, GameState


def character_attack(character: Character) -> AttackProfile:
    """The attack with the weapon in hand."""
    weapon = character.weapon_in_hand()
    ability_modifier = character.abilities.modifier(weapon.ability)
    return AttackProfile(
        name=weapon.name,
        attack_bonus=ability_modifier + character.proficiency_bonus,
        damage_dice=weapon.damage_dice,
        damage_modifier=ability_modifier,
        damage_type=weapon.damage_type,
        damage_penalty=weapon.damage_penalty,
        ranged=weapon.ranged,
    )


def has_advantage(state: GameState, creature_id: str) -> bool:
    """A creature nobody has seen yet, or a pack with another of its side in reach of
    the same target (Pack Tactics)."""
    pack = "pack_tactics" in state.creatures[creature_id].traits and any(
        c.creature_id != creature_id and in_reach(state, c.creature_id)
        for c in hostiles_present(state))
    return pack or creature_id in state.unseen


def shoots_in_a_melee(state: GameState, attacker_id: str, attack: AttackProfile) -> bool:
    """A ranged attack with an enemy in reach has disadvantage (SRD 5.2)."""
    if is_party_member(state, attacker_id):
        enemy_near = any(in_reach(state, c.creature_id) for c in hostiles_present(state))
    else:
        enemy_near = in_reach(state, attacker_id)
    return attack.ranged and enemy_near


def resolve_attack(
    state: GameState, attacker_id: str, target_id: str, attack: AttackProfile, dice: DicePort,
    opportunity: bool = False,
) -> list[Event]:
    """Whoever strikes with a blade from a distance closes in first, in the same turn."""
    creature_id = target_id if is_party_member(state, attacker_id) else attacker_id
    events: list[Event] = []
    if not attack.ranged and not in_reach(state, creature_id):
        events.append(DistanceChanged(actor_id=attacker_id, target_id=creature_id, in_reach=True))
        state = apply_events(state, events)
    hampered = shoots_in_a_melee(state, attacker_id, attack)
    if is_party_member(state, attacker_id):
        d20, rolls, mode, ends = character_d20(state.party[attacker_id], dice,
                                               disadvantage=hampered)
    else:
        d20, rolls, mode = roll_d20(dice, advantage=has_advantage(state, attacker_id),
                                    disadvantage=hampered)
        ends = None
    target_ac = armor_class_of(state, target_id)
    critical = d20 == 20
    hit = critical or (d20 != 1 and d20 + attack.attack_bonus >= target_ac)
    events.append(
        AttackRolled(
            actor_id=attacker_id,
            target_id=target_id,
            attack_name=attack.name,
            d20=d20,
            attack_bonus=attack.attack_bonus,
            target_armor_class=target_ac,
            hit=hit,
            critical=critical,
            d20_rolls=rolls,
            roll_mode=mode,
            ends_condition=ends,
            opportunity=opportunity,
        )
    )
    if not hit:
        return events

    damage = parse_dice(attack.damage_dice)
    parts = [damage]
    if mode == "advantage" and attack.advantage_dice:
        parts.append(parse_dice(attack.advantage_dice))
    times = 2 if critical else 1
    rolls = [r for p in parts for r in dice.roll(f"{p.count * times}d{p.sides}").rolls]
    modifier = damage.modifier + attack.damage_modifier
    penalty = dice.roll(attack.damage_penalty).rolls if attack.damage_penalty else []
    amount = max(0, sum(rolls) + modifier - sum(penalty))
    events.append(
        DamageDealt(
            actor_id=attacker_id,
            target_id=target_id,
            rolls=rolls,
            modifier=modifier,
            amount=amount,
            damage_type=attack.damage_type,
            penalty_rolls=penalty,
        )
    )
    if hp_of(state, target_id) - amount <= 0:
        events.append(dropped_to_zero(state, target_id, attacker_id))
    return events
