"""How creatures fight (BUILD_PLAN 8.1): near and far, and each behaviour, one turn
at a time with fixed dice. The same in play: tests/playthroughs/test_behaviours.py."""

import pytest

from solo_dm.core.rules.rules_attacks import character_attack, resolve_attack
from solo_dm.core.state.apply import apply_events
from solo_dm.core.state.combatants import is_up
from solo_dm.core.state.models import AttackProfile, Weapon
from solo_dm.core.turn.combat import active_combatant, end_party_turn, start_combat
from solo_dm.core.turn.intent import Intent
from solo_dm.core.turn.resolve import resolve_intent

from ..fakes import FixedDice
from .adventure_fixture import tiny_adventure
from .builders import fighter, goblin, state_with

BOW = AttackProfile(name="Shortbow", attack_bonus=4, damage_dice="1d6", damage_modifier=2,
                    damage_type="piercing", ranged=True, advantage_dice="1d4")


def creature(creature_id="goblin", **changes):
    return goblin(creature_id).model_copy(update=changes)


def archer(**changes):
    blade = goblin().attacks[0]
    return creature(attacks=(blade, BOW), behaviours=("shoots",), **changes)


def begin(state, faces):
    """Combat started by walking in; the party goes first."""
    return apply_events(state, start_combat(state, FixedDice(faces)))


def kinds(events):
    return [e.type for e in events]


def test_a_shooter_starts_at_a_distance_and_stays_there():
    state = begin(state_with(fighter(), creatures=[archer()]), [18, 2])
    assert state.at_a_distance == ("goblin",)
    events = end_party_turn(state, FixedDice([3]))
    assert kinds(events) == ["turn_started", "attack_rolled", "turn_started"]
    assert (events[1].attack_name, events[1].roll_mode) == ("Shortbow", None)


def test_a_shooter_in_reach_draws_its_blade_unless_it_is_nimble():
    near = begin(state_with(fighter(), creatures=[archer()]), [18, 2]).model_copy(
        update={"at_a_distance": ()})
    assert end_party_turn(near, FixedDice([3]))[1].attack_name == "Scimitar"
    nimble = near.model_copy(update={"creatures": {"goblin": archer(traits=("nimble_escape",))}})
    events = end_party_turn(nimble, FixedDice([3]))
    assert kinds(events)[1:3] == ["distance_changed", "attack_rolled"]
    assert (events[1].in_reach, events[2].attack_name) == (False, "Shortbow")


def test_with_only_a_bow_it_shoots_in_reach_with_disadvantage():
    state = begin(state_with(fighter(), creatures=[creature(attacks=(BOW,))]), [18, 2])
    assert state.at_a_distance == ("goblin",)
    shot = end_party_turn(state.model_copy(update={"at_a_distance": ()}), FixedDice([15, 4]))[1]
    assert (shot.roll_mode, shot.d20, shot.d20_rolls) == ("disadvantage", 4, [15, 4])


def test_without_the_behaviour_it_closes_in_whatever_it_carries():
    state = begin(state_with(fighter(), creatures=[creature(attacks=archer().attacks)]), [18, 2])
    assert state.at_a_distance == ()
    far = state.model_copy(update={"at_a_distance": ("goblin",)})
    events = end_party_turn(far, FixedDice([3]))
    assert (events[1].type, events[1].in_reach, events[2].attack_name) == (
        "distance_changed", True, "Scimitar")


def test_a_hero_with_a_bow_has_disadvantage_only_with_an_enemy_in_reach():
    bow = Weapon(weapon_id="bow", name="Longbow", ability="DEX", damage_dice="1d8",
                 damage_type="piercing", ranged=True)
    hero = fighter().model_copy(update={"weapons": (bow,)})
    far = begin(state_with(hero, creatures=[archer()]), [18, 2])
    shoot = character_attack(far.party["hero"])
    assert resolve_attack(far, "hero", "goblin", shoot, FixedDice([3]))[0].roll_mode is None
    near = far.model_copy(update={"at_a_distance": ()})
    shot = resolve_attack(near, "hero", "goblin", shoot, FixedDice([3, 9]))[0]
    assert shot.roll_mode == "disadvantage"


def test_an_ambusher_surprises_the_party_and_strikes_once_with_advantage():
    lurker = creature(behaviours=("ambushes",), stealth=6,
                      attacks=(goblin().attacks[0].model_copy(update={"advantage_dice": "1d4"}),))
    state = state_with(fighter(), creatures=[lurker])
    # The hero rolls two dice and keeps the 5; the goblin's blow has advantage: 15, and
    # 1d6 + 1d4 + 2. Then it is seen.
    events = start_combat(state, FixedDice([17, 5, 12, 6, 15, 3, 2]))
    assert events[0].ambushers == ["goblin"] and events[0].initiative[0].d20_rolls == [17, 5]
    assert (events[2].roll_mode, events[3].amount) == ("advantage", 7)
    after = apply_events(state, events)
    assert after.unseen == ()
    assert end_party_turn(after, FixedDice([3]))[1].roll_mode is None


def test_an_ambusher_the_hero_sees_is_no_surprise():
    clumsy = creature(behaviours=("ambushes",), stealth=-1)  # 9 against a passive 13
    events = start_combat(state_with(fighter(), creatures=[clumsy]), FixedDice([18, 2]))
    assert (events[0].ambushers, events[0].initiative[0].d20_rolls) == ([], [18])


def test_it_flees_when_badly_hurt_and_the_hero_strikes_as_it_runs():
    state = begin(state_with(fighter(), creatures=[creature(hp=5, behaviours=("flees",))]),
                  [18, 2]).model_copy(update={"items_carried": {"key": "goblin"}})
    events = end_party_turn(state, FixedDice([2]))
    assert kinds(events) == ["turn_started", "attack_rolled", "creature_fled", "combat_ended"]
    assert events[1].actor_id == "hero" and events[1].opportunity
    after = apply_events(state, events)
    gone = after.creatures["goblin"]
    assert (gone.alive, gone.defeated, is_up(after, "goblin")) == (True, True, False)
    assert (after.items_on_floor, after.items_carried) == ({"key": "cave"}, {})


def test_the_strike_as_it_runs_can_kill_it():
    state = begin(state_with(fighter(), creatures=[creature(hp=5, behaviours=("flees",))]), [18, 2])
    events = end_party_turn(state, FixedDice([12, 3, 3]))
    assert kinds(events)[1:] == ["attack_rolled", "damage_dealt", "creature_died", "combat_ended"]


@pytest.mark.parametrize("changes, far", [({"traits": ("nimble_escape",)}, ()), ({}, ("goblin",))])
def test_nobody_strikes_at_a_nimble_or_distant_runaway(changes, far):
    runaway = creature(hp=5, behaviours=("flees",), **changes)
    state = begin(state_with(fighter(), creatures=[runaway]), [18, 2]).model_copy(
        update={"at_a_distance": far})
    assert kinds(end_party_turn(state, FixedDice([]))) == [
        "turn_started", "creature_fled", "combat_ended"]


def test_it_surrenders_once_and_the_others_fight_on():
    state = begin(state_with(fighter(), creatures=[
        creature("a", hp=5, behaviours=("surrenders",)), creature("b")]), [18, 2, 1])
    events = end_party_turn(state, FixedDice([3]))
    assert kinds(events) == ["turn_started", "creature_surrendered", "turn_started",
                             "attack_rolled", "turn_started"]
    after = apply_events(state, events)
    assert (after.creatures["a"].attitude, after.in_combat) == ("indifferent", True)
    # Attacked again it is hostile again, and now fights to the death.
    angry = after.creatures["a"].model_copy(update={"attitude": "hostile"})
    after = after.model_copy(update={"creatures": {**after.creatures, "a": angry}})
    assert [e.actor_id for e in end_party_turn(after, FixedDice([3, 3]))
            if e.type == "attack_rolled"] == ["a", "b"]


def test_a_pack_has_advantage_until_one_is_left_in_reach():
    wolves = [creature(i, traits=("pack_tactics",)) for i in "ab"]
    state = begin(state_with(fighter(), creatures=wolves), [18, 2, 1])
    bites = [e for e in end_party_turn(state, FixedDice([3, 4, 3, 4]))
             if e.type == "attack_rolled"]
    assert [b.roll_mode for b in bites] == ["advantage", "advantage"]
    apart = state.model_copy(update={"at_a_distance": ("b",)})
    # The first bites alone; the second closes in, and then they are two again.
    bites = [e for e in end_party_turn(apart, FixedDice([3, 3, 4])) if e.type == "attack_rolled"]
    assert [b.roll_mode for b in bites] == [None, "advantage"]


def _two_heroes():
    """The goblin has picked the ally: the die says 1 of [ally, hero]."""
    state = state_with(fighter("ally"), fighter("hero"), creatures=[goblin(location="den")],
                       location="den")
    state = apply_events(state, start_combat(state, FixedDice([18, 3, 15])))
    state = apply_events(state, end_party_turn(state, FixedDice([1, 2])))
    assert (state.fighting, active_combatant(state)) == ({"goblin": "ally"}, "hero")
    return state


def _next_target(state, faces):
    while True:
        events = end_party_turn(state, FixedDice(faces))
        attacks = [e for e in events if e.type == "attack_rolled"]
        if attacks:
            return attacks[0].target_id
        state = apply_events(state, events)


def test_with_a_party_of_two_a_creature_stays_on_its_fighter():
    assert _next_target(_two_heroes(), [2]) == "ally"  # one die: the attack, no new pick


def test_it_turns_to_the_other_when_its_fighter_is_down():
    state = _two_heroes()
    down = state.party["ally"].model_copy(update={"defeated": True})
    state = state.model_copy(update={"party": {**state.party, "ally": down}})
    assert _next_target(state, [2]) == "hero"


def test_a_player_can_draw_it_away():
    taunt = Intent(action="taunt", target_id="goblin")
    state = _two_heroes()
    drawn = resolve_intent(state, tiny_adventure(), "hero", taunt, FixedDice([2]))
    assert kinds(drawn.events)[0] == "creature_drawn"
    after = apply_events(state, drawn.events)
    assert after.fighting == {"goblin": "hero"}
    assert _next_target(after, [2]) == "hero"


def test_one_hero_alone_has_its_attention_already():
    state = begin(state_with(fighter(), creatures=[goblin(location="den")], location="den"),
                  [18, 2])
    taunt = Intent(action="taunt", target_id="goblin")
    result = resolve_intent(state, tiny_adventure(), "hero", taunt, FixedDice([]))
    assert (result.events, result.blocked) == (
        [], "You already have the Goblin Warrior's full attention.")


def test_to_strike_at_a_distant_creature_the_hero_closes_in():
    far = archer(location="den")
    state = begin(state_with(fighter(), creatures=[far], location="den"), [18, 2])
    strike = Intent(action="attack", target_id="goblin")
    events = resolve_intent(state, tiny_adventure(), "hero", strike, FixedDice([2, 3])).events
    assert [(e.type, e.actor_id) for e in events[:2]] == [
        ("distance_changed", "hero"), ("attack_rolled", "hero")]
    assert apply_events(state, events[:1]).at_a_distance == ()


def test_the_hero_who_starts_a_fight_with_a_blow_has_had_his_turn():
    bystander = goblin(location="den").model_copy(update={"attitude": "indifferent"})
    state = state_with(fighter(), creatures=[bystander], location="den")
    strike = Intent(action="attack", target_id="goblin")
    # Initiative 20 against 4, a miss; then the goblin's blow, before the next turn.
    events = resolve_intent(state, tiny_adventure(), "hero", strike,
                            FixedDice([18, 2, 3, 4])).events
    assert [e.actor_id for e in events if e.type == "attack_rolled"] == ["hero", "goblin"]
    # A first blow that kills ends the fight at once.
    events = resolve_intent(state, tiny_adventure(), "hero", strike,
                            FixedDice([18, 2, 15, 5, 5])).events
    assert kinds(events)[-2:] == ["creature_died", "combat_ended"]


@pytest.mark.parametrize("gives_up, event", [
    ("flees", "creature_fled"), ("surrenders", "creature_surrendered")])
def test_the_first_blow_does_not_land_on_one_who_gave_up_before_it(gives_up, event):
    """The bystander is badly hurt and quicker; its friend fights on."""
    weak = creature(hp=5, location="den", attitude="indifferent", behaviours=(gives_up,),
                    traits=("nimble_escape",))
    state = state_with(fighter(), creatures=[weak, creature("friend", location="den")],
                       location="den")
    adventure = tiny_adventure(entities=[
        {"id": i, "srd_ref": "goblin_warrior", "location": "den", "attitude": "indifferent"}
        for i in ("goblin", "friend")])
    # Initiative: hero 5, goblin 20, friend 1. The goblin gives up; the friend misses.
    events = resolve_intent(state, adventure, "hero",
                            Intent(action="attack", target_id="goblin"),
                            FixedDice([5, 20, 1, 3, 3])).events
    assert event in kinds(events)
    assert [e.actor_id for e in events if e.type == "attack_rolled"] == ["friend"]


def test_one_that_gave_up_and_fights_again_is_not_defeated():
    """Else its guard would stand open while it is swinging."""
    gave_up = creature(hp=5, surrendered=True, attitude="indifferent")
    assert gave_up.defeated
    assert not gave_up.model_copy(update={"attitude": "hostile"}).defeated
