"""Scripted playthroughs (plan 6, level 2): the real wiring and terminal harness,
FakeLLM for interpretation and narration, SeededDice for rolls."""

import io

from rich.console import Console

from solo_dm.composition_root import build_terminal_game
from solo_dm.infrastructure.dice.seeded_dice import SeededDice
from solo_dm.infrastructure.llm.fake_llm import FakeLLM

CORE_WIN = (
    ["go north", "go east"] + ["attack goblin"] * 8
    + ["search goblin", "take key", "go west", "unlock north", "go north", "take amulet"]
)
GOBLIN_FIGHT = ["go east"] + ["attack goblin"] * 10 + ["take totem"]


def play(adventure_id, lines, seed=0):
    output = io.StringIO()
    game = build_terminal_game(
        adventure_id, SeededDice(seed), FakeLLM(), Console(file=output, width=100)
    )
    remaining = iter(lines)

    def read_line():
        try:
            return next(remaining)
        except StopIteration:
            raise EOFError from None

    outcome = game.run(read_line)
    events = [e.type for turn in game.session.turns for e in turn.events]
    return outcome, events, game, output.getvalue()


def test_core_five_rooms_plays_from_start_to_win():
    outcome, events, game, text = play("core_five_rooms", CORE_WIN, seed=0)
    assert outcome == "won"
    assert "creature_died" in events and "door_unlocked" in events
    assert game.session.state.party["hero"].inventory == ("iron_key", "sunken_amulet")
    assert "You have won the adventure!" in text


def test_core_five_rooms_can_be_lost():
    outcome, events, game, text = play("core_five_rooms", CORE_WIN, seed=21)
    assert outcome == "lost"
    assert events[-2:] == ["combat_ended", "adventure_lost"]
    assert game.session.state.party["hero"].defeated is True


def test_scenario_goblin_fight_won_and_lost():
    assert play("scenarios/goblin_fight", GOBLIN_FIGHT, seed=0)[0] == "won"
    assert play("scenarios/goblin_fight", GOBLIN_FIGHT, seed=21)[0] == "lost"


def test_scenario_locked_door_with_the_key():
    lines = ["go north", "take key", "unlock north", "go north", "take token"]
    outcome, events, _, text = play("scenarios/locked_door", lines)
    assert outcome == "won"
    assert "The way north is locked." in text  # the first 'go north' was blocked


def test_scenario_locked_door_by_picking_the_lock():
    lines = ["unlock north"] * 8 + ["go north", "take token"]
    outcome, events, game, _ = play("scenarios/locked_door", lines, seed=0)
    assert outcome == "won"
    unlocked = [e for t in game.session.turns for e in t.events if e.type == "door_unlocked"]
    assert unlocked[0].method == "picked"


def test_builtin_commands_answer_without_a_model_turn():
    lines = ["go north", "help", "inv", "hp", "look", "map", "flag too vague", "save"]
    _, _, game, text = play("core_five_rooms", lines)
    assert len(game.session.turns) == 1  # only 'go north' went through the pipeline
    assert game.session.turns[0].flag_note == "too vague"
    assert "pack: Coins (18 gp)" in text and "Fighter: 12/12 HP" in text
    assert "* Pillared Hall: south -> Mossy Entrance" in text
    assert "go south (Mossy Entrance) · go east" in text and "go north (locked)" in text
    assert "This game is not stored as a campaign." in text


def test_pick_up_takes_the_key_instead_of_picking_a_lock():
    _, events, game, _ = play("scenarios/locked_door", ["pick up key"])
    assert "item_taken" in events
    assert "door_unlocked" not in events


def test_use_key_unlocks_the_locked_door():
    lines = ["take key", "use key", "go north", "take token"]
    outcome, events, _, _ = play("scenarios/locked_door", lines)
    assert "door_unlocked" in events
    assert outcome == "won"


def test_core_five_rooms_hidden_things():
    lines = ["go north", "take ring", "go west"] + ["search"] * 6 + ["take chalice", "inv"]
    _, events, game, text = play("core_five_rooms", lines, seed=0)
    assert "You notice the Tarnished Ring." in text  # passive Perception on entering the hall
    found = [e.method for turn in game.session.turns for e in turn.events
             if e.type == "hidden_found"]
    assert found == ["passive", "search"]
    assert game.session.state.party["hero"].inventory == ("tarnished_ring", "silver_chalice")


def test_the_key_must_be_taken_from_the_goblins_body():
    lines = ["go north", "go east"] + ["attack goblin"] * 8 + ["take key"]
    _, _, game, _ = play("core_five_rooms", lines, seed=0)
    assert "iron_key" not in game.session.state.party["hero"].inventory


def test_scenario_ability_check_fallback_wins_by_persuasion():
    lines = ["climb the cliff", "persuade the gatekeeper", "persuade the gatekeeper"]
    outcome, events, game, text = play("scenarios/ability_check", lines, seed=6)
    assert outcome == "won"
    assert all(turn.fallback for turn in game.session.turns)
    assert {"cliff_climbed", "passage_granted"} <= set(game.session.state.quest_flags)
    assert "You have won the adventure!" in text


def test_scenario_ability_check_fallback_can_fail_and_change_nothing():
    lines = ["persuade the gatekeeper"] * 3
    outcome, events, game, _ = play("scenarios/ability_check", lines, seed=0)
    assert outcome == "playing"
    assert set(events) == {"check_rolled"} and game.session.state.quest_flags == ()


def test_scenario_stuck_door_is_forced_open():
    lines = ["go north", "force north"] + ["force north"] * 5 + ["go north", "take lantern"]
    outcome, events, _, text = play("scenarios/stuck_door", lines)
    assert "stuck" in text
    assert "door_unlocked" in events and outcome == "won"


def test_scenario_trapped_corridor_springs_its_traps():
    outcome, events, game, text = play("scenarios/trapped_corridor",
                                       ["go north", "go north", "take idol"])
    assert events.count("hazard_sprung") == 2 and outcome == "won"
    assert "Falling Rocks" in text and "Spike Pit" in text



def test_scenario_fountain_and_potion_opens_doors_with_a_coin():
    lines = ["go north", "take coin", "take potion", "toss the coin into the fountain",
             "go north", "drink the potion", "take crown"]
    outcome, events, game, text = play("scenarios/fountain_and_potion", lines)
    assert events.count("door_unlocked") == 2 and "item_used" in events
    assert "copper_coin" not in game.session.state.party["hero"].inventory
    assert "potion" not in game.session.state.party["hero"].inventory
    assert outcome == "won"


def test_scenario_coin_purse_pays_one_coin_and_keeps_the_rest():
    # Azzinax flag 19: "I threw one piece of silver in the fountain. I received 8.
    # Now I have none."
    outcome, events, game, text = play(
        "scenarios/coin_purse", ["take purse", "toss a coin into the well", "inv", "go north",
                                 "take bell"])
    assert outcome == "won"
    assert events[:3] == ["coins_taken", "coins_spent", "quest_flag_set"]
    assert str(game.session.state.party["hero"].coins) == "18 gp, 7 sp"
    assert "pack: Coins (18 gp, 7 sp)" in text


def test_scenario_cursed_hammer_wields_the_found_weapon_and_its_curse_bites():
    lines = ["take warhammer", "wield the warhammer", "inv", "go east"] + ["attack goblin"] * 12
    outcome, events, game, text = play("scenarios/cursed_hammer", lines + ["take totem"])
    assert outcome == "won"
    assert "weapon_wielded" in events
    hits = [e for t in game.session.turns for e in t.events
            if e.type == "damage_dealt" and e.actor_id == "hero"]
    assert hits and all(len(h.penalty_rolls) == 1 for h in hits)
    assert "wields Bejewelled Warhammer, carries Greatsword" in text


# M8.5: the four engine gaps from the Azzinax trial, one scenario each.

def test_scenario_spore_gas_gives_disadvantage_on_the_next_roll():
    lines = ["go north"] + ["force north"] * 4 + ["go north", "take lantern"]
    outcome, events, game, text = play("scenarios/spore_gas", lines, seed=1)
    assert outcome == "won"
    assert events[3:6] == ["saving_throw_rolled", "condition_gained", "check_rolled"]
    rolls = [e for turn in game.session.turns for e in turn.events if e.type == "check_rolled"]
    assert (len(rolls[0].d20_rolls), rolls[0].roll_mode) == (2, "disadvantage")
    assert (len(rolls[1].d20_rolls), rolls[1].roll_mode) == (1, None)
    assert "unsteady" in text
    assert game.session.state.party["hero"].conditions == ()


def test_scenario_ledge_leap_waits_for_the_goblin_and_a_fall_lowers_the_dc():
    lines = ["leap onto the ledge"] + ["attack goblin"] * 8 + ["leap onto the ledge"] * 4
    outcome, events, game, _ = play("scenarios/ledge_leap", lines, seed=20)
    assert outcome == "won"
    checks = [e for turn in game.session.turns for e in turn.events if e.type == "check_rolled"]
    # While the goblin lives the leap is no challenge: a fallback roll that changes nothing.
    assert game.session.turns[0].fallback and checks[0].dc == 15
    assert [(c.dc, c.success) for c in checks[1:]] == [(10, False), (5, True)]
    assert events.count("challenge_failed") == 1
    assert game.session.state.party_location == "ledge"


def test_scenario_two_offers_takes_one_and_wins_on_coming_home():
    lines = ["take purse", "take potion", "go east", "take bell", "go west"]
    outcome, events, game, text = play("scenarios/two_offers", lines)
    assert outcome == "won"
    assert "elders_potion" not in game.session.state.party["hero"].inventory
    assert str(game.session.state.party["hero"].coins).endswith("8 sp")
    assert events[-2:] == ["quest_flag_set", "adventure_won"]


def test_scenario_rope_and_catwalk_hides_the_gem_until_the_climb():
    lines = ["take gem", "climb the rope", "go down", "go up", "take gem"]
    outcome, events, game, text = play("scenarios/rope_and_catwalk", lines, seed=0)
    assert outcome == "won"
    assert game.session.turns[0].events == []  # the gem cannot be seen from the floor
    assert events.count("check_rolled") == 1  # back up without a second climb
