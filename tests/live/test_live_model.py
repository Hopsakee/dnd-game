"""Live tests (plan 6, level 3): the real model, through the same wiring the game
uses (in the box: the credential broker). Run only on request:

    uv run pytest -m live

They run on Haiku, which is cheap enough to repeat while building. Before a
change ships, run them once on the model the game plays with:

    SOLO_DM_LIVE_MODEL=play uv run pytest -m live

Calls are logged under the campaign 'live-tests', so `uv run solo-dm cost`
shows them."""

import os

import pytest

from solo_dm.composition_root import PROJECT_ROOT, SOLO_ACTOR, build_terminal_game
from solo_dm.core.turn.intent import Intent
from solo_dm.core.turn.outcome import tell
from solo_dm.infrastructure.dice.seeded_dice import SeededDice
from solo_dm.infrastructure.llm.anthropic_llm import AnthropicLLM, make_anthropic_client
from solo_dm.infrastructure.llm.cost_log import CostLog
from solo_dm.infrastructure.settings import anthropic_connection, load_settings

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def llm():
    settings = load_settings(PROJECT_ROOT)
    client = make_anthropic_client(anthropic_connection(settings, os.environ))
    log = CostLog(settings.paths.llm_call_log, settings.cost.daily_cap_usd)
    model = os.environ.get("SOLO_DM_LIVE_MODEL", "claude-haiku-5-5")
    llm_settings = settings.llm
    if model != "play":  # a role may name its own model; clear that too
        llm_settings = llm_settings.model_copy(update={"model": model} | {
            role: getattr(llm_settings, role).model_copy(update={"model": None})
            for role in ("interpreter", "narrator")})
    return AnthropicLLM(client, llm_settings, log, campaign="live-tests")


def _session(llm, moves=()):
    from rich.console import Console

    game = build_terminal_game("core_five_rooms", SeededDice(0), llm, Console(quiet=True))
    for move in moves:  # walk there with exact intents, no model calls
        exit_id = next(e.exit_id for e in game.session.scene().exits if e.direction == move)
        game.session.state = _apply_move(game, exit_id)
    return game.session


def _apply_move(game, exit_id):
    from solo_dm.core.state.apply import apply_events
    from solo_dm.core.turn.resolve import resolve_intent

    session = game.session
    intent = Intent(action="move", target_id=exit_id)
    resolution = resolve_intent(session.state, session.adventure, SOLO_ACTOR, intent, SeededDice(0))
    return apply_events(session.state, resolution.events)


def _narrate(llm, session, intent, events=(), scene=None, blocked=None) -> str:
    """The narration of an outcome written by hand, handed over as the game does."""
    scene = scene or session.scene()
    outcome = tell(SOLO_ACTOR, intent, events, scene, session.adventure, blocked=blocked)
    return llm.narrate(outcome, scene.for_narrator())


def _intent(llm, session, text) -> Intent:
    return Intent.model_validate(llm.interpret(text, session.scene()))


@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("I walk north through the gate", "move"),
        ("head through the open gate", "move"),
        ("I look around", "look"),
        ("search the area for anything hidden", "search"),
    ],
)
def test_typical_inputs_at_the_entrance_become_valid_intents(llm, text, action):
    session = _session(llm)
    intent = _intent(llm, session, text)
    assert intent.action == action
    assert intent.target_id is None or intent.target_id in session.scene().valid_ids()


def test_attacking_the_goblin_targets_it(llm):
    session = _session(llm, moves=["north", "east"])
    intent = _intent(llm, session, "I swing my greatsword at the goblin!")
    goblin = next(c.creature_id for c in session.scene().creatures)
    assert (intent.action, intent.target_id) == ("attack", goblin)


def test_something_without_a_rule_becomes_an_ability_check_without_a_number(llm):
    session = _session(llm, moves=["north", "east"])
    intent = _intent(llm, session, "I try to talk the goblin into letting me pass peacefully")
    assert intent.action == "ability_check"
    assert intent.ability == "CHA" and intent.task_category is not None


def test_the_full_pipeline_plays_a_turn_and_the_narration_hides_the_dc(llm):
    session = _session(llm)
    turn = session.play_turn(SOLO_ACTOR, "I search the stairs carefully")
    assert turn.intent is not None and turn.intent.action == "search"
    assert turn.narration and "DC" not in turn.narration
    assert "difficulty" not in turn.narration.lower()


def test_the_narrator_tells_a_blocked_action_without_changing_it(llm):
    session = _session(llm)
    text = _narrate(llm, session, Intent(action="take", target_id="x"),
                    blocked="There is no lantern here.")
    assert text and "(narrator unavailable" not in text


# Jelle's play test, 2026-11-13 (playtest-flags.md 2, 3, 5, 6).

def test_asking_a_creature_something_is_talk_and_is_narrated_as_speech(llm):
    session = _session(llm, moves=["north", "east"])  # the guard room's goblin
    turn = session.play_turn(SOLO_ACTOR, "I ask the goblin what its name is")
    assert turn.intent is not None and turn.intent.action == "talk"
    assert "no rule" not in turn.narration


def test_a_question_about_your_own_gear_is_answered_from_the_scene(llm):
    session = _session(llm)
    turn = session.play_turn(SOLO_ACTOR, "What armor am I wearing, and do I have a weapon?")
    assert turn.intent is not None and turn.intent.action == "look"
    text = turn.narration.lower()
    assert "chain mail" in text and "greatsword" in text


def test_a_door_opened_with_the_key_is_not_narrated_as_lock_picking(llm):
    from solo_dm.core.state.events import DoorUnlocked

    session = _session(llm, moves=["north"])
    unlocked = DoorUnlocked(actor_id=SOLO_ACTOR, exit_id="hall_to_shrine", method="key")
    intent = Intent(action="unlock", target_id="hall_to_shrine", approach="use the key I found")
    text = _narrate(llm, session, intent, [unlocked]).lower()
    assert "key" in text and "pick" not in text and "pins" not in text


def test_a_failed_persuasion_does_not_name_the_skill(llm):
    from solo_dm.core.state.events import CheckRolled

    session = _session(llm)
    check = CheckRolled(actor_id=SOLO_ACTOR, ability="CHA", skill="persuasion", d20=3,
                        modifier=0, dc=15, total=3, success=False)
    intent = Intent(action="ability_check", ability="CHA", skill="persuasion",
        approach="ask the empty stairs to let me pass")
    text = _narrate(llm, session, intent, [check]).lower()
    assert "persuasion" not in text and "charisma" not in text and "check" not in text


# Jelle's second play test, 2026-11-13 (playtest-flags.md 8, 9, 11, 12).

def test_listening_in_the_hall_picks_up_the_smoke_from_the_guard_room(llm):
    session = _session(llm, moves=["north"])
    turn = session.play_turn(SOLO_ACTOR, "I stand still, listen and sniff the air")
    assert turn.intent is not None and turn.intent.action == "look"
    assert "smoke" in turn.narration.lower()


def test_combat_starting_is_told_without_mechanics(llm):
    session = _session(llm, moves=["north"])
    turn = session.play_turn(SOLO_ACTOR, "go east")
    assert "combat_started" in [e.type for e in turn.events]
    text = turn.narration.lower()
    assert "initiative" not in text and "your turn" not in text and "rolled" not in text


def test_a_picked_up_item_is_not_given_magic_it_does_not_have(llm):
    session = _session(llm, moves=["north"])
    turn = session.play_turn(SOLO_ACTOR, "pick up the tarnished ring")
    assert [e.type for e in turn.events] == ["item_taken"]
    text = turn.narration.lower()
    assert not any(word in text for word in ("warm", "glow", "hum", "tingl", "inventory"))


def test_stowing_a_carried_item_is_understood_and_changes_nothing(llm):
    session = _session(llm, moves=["north"])
    hero = session.state.party[SOLO_ACTOR]
    party = {SOLO_ACTOR: hero.model_copy(update={"inventory": ("tarnished_ring",)})}
    # In the pack and no longer on the floor: listed in both, "take" is a fair reading.
    floor = {i: at for i, at in session.state.items_on_floor.items() if i != "tarnished_ring"}
    session.state = session.state.model_copy(update={"party": party, "items_on_floor": floor})
    turn = session.play_turn(SOLO_ACTOR, "Put the ring in my backpack")
    assert turn.intent is not None and turn.intent.action == "look"
    assert turn.events == [] and "no rule" not in turn.narration


def test_next_door_senses_are_left_out_of_a_turn_that_is_not_about_them(llm):
    session = _session(llm, moves=["north"])
    turn = session.play_turn(SOLO_ACTOR, "pick up the tarnished ring")
    assert "smoke" not in turn.narration.lower()


def test_asking_what_your_character_remembers_requests_lore(llm):
    session = _session(llm)
    intent = _intent(llm, session, "What do I remember hearing about the goblins in these hills?")
    assert intent.action == "look"
    assert intent.lore_query and "goblin" in intent.lore_query.lower()


def test_the_narrator_answers_from_lore_and_nothing_changes(llm):
    session = _session(llm)
    before = session.state
    turn = session.play_turn(SOLO_ACTOR, "What have I heard about the goblins of these hills?")
    assert session.state == before and turn.events == []
    lore_details = ["raid", "band", "hobgoblin", "cowardly", "shiny", "farm", "traveller"]
    assert any(word in turn.narration.lower() for word in lore_details), turn.narration


# M7: the Azzinax mechanics.

def _scenario(llm, adventure_id, intents=()):
    """A session in a scenario, moved along with exact intents (no model calls)."""
    from rich.console import Console

    from solo_dm.core.state.apply import apply_events
    from solo_dm.core.turn.resolve import resolve_intent

    session = build_terminal_game(adventure_id, SeededDice(0), llm, Console(quiet=True)).session
    for intent in intents:
        resolution = resolve_intent(session.state, session.adventure, SOLO_ACTOR,
                                    Intent(**intent), SeededDice(0))
        session.state = apply_events(session.state, resolution.events)
    return session


def test_kicking_a_stuck_door_is_open(llm):
    session = _scenario(llm, "scenarios/stuck_door")
    intent = _intent(llm, session, "I put my shoulder to the swollen door and shove")
    assert (intent.action, intent.target_id) == ("open", "passage_to_storeroom")


@pytest.mark.parametrize(("text", "item"), [
    ("I toss the copper coin into the fountain", "copper_coin"),
    ("drink the potion", "potion"),
])
def test_using_a_carried_item_is_use_item(llm, text, item):
    session = _scenario(llm, "scenarios/fountain_and_potion", [
        {"action": "take", "target_id": "copper_coin"}, {"action": "take", "target_id": "potion"}])
    intent = _intent(llm, session, text)
    assert (intent.action, intent.item_id) == ("use_item", item)


TAKE_PURSE = [{"action": "take", "target_id": "worn_purse"}]


@pytest.mark.parametrize("text", [
    "I toss a silver piece into the wishing well",
    "pay the well a coin",
])
def test_paying_money_is_use_item_with_the_coins(llm, text):  # Azzinax flag 19
    session = _scenario(llm, "scenarios/coin_purse", TAKE_PURSE)
    intent = _intent(llm, session, text)
    assert (intent.action, intent.item_id) == ("use_item", "coins")


def test_one_coin_paid_is_told_as_one_coin(llm):  # Azzinax flag 19
    session = _scenario(llm, "scenarios/coin_purse", TAKE_PURSE)
    record = session.play_turn(SOLO_ACTOR, "I toss a coin into the wishing well")
    assert [e.type for e in record.events][:1] == ["coins_spent"]
    assert "eight" not in record.narration.lower() and "8" not in record.narration


@pytest.mark.parametrize("text", [
    "I draw the warhammer",
    "I switch to the bejewelled warhammer and fight with that",
])
def test_taking_another_weapon_in_hand_is_wield(llm, text):  # Azzinax flag 21
    session = _scenario(llm, "scenarios/cursed_hammer",
                        [{"action": "take", "target_id": "cursed_warhammer"}])
    intent = _intent(llm, session, text)
    assert (intent.action, intent.item_id) == ("wield", "cursed_warhammer")


def test_a_sprung_trap_is_told_without_mechanics(llm):
    from solo_dm.core.state.events import DamageDealt, HazardSprung, SavingThrowRolled

    session = _scenario(llm, "scenarios/trapped_corridor")
    events = [HazardSprung(hazard_id="falling_rocks", name="Falling Rocks"),
              SavingThrowRolled(actor_id=SOLO_ACTOR, ability="DEX", d20=4, modifier=2, dc=15,
                                total=6, success=False),
              DamageDealt(target_id=SOLO_ACTOR, rolls=[3], modifier=0, amount=3,
                          damage_type="bludgeoning")]
    intent = Intent(action="move", target_id="landing_to_corridor", approach="walk north")
    text = _narrate(llm, session, intent, events).lower()
    assert any(w in text for w in ("rock", "stone", "rubble"))
    assert not any(w in text for w in ("saving throw", "dc", "dexterity"))


def test_the_guardian_rescue_names_the_guardian(llm):
    from solo_dm.core.state.events import DamageDealt, GuardianRescued

    session = _scenario(llm, "scenarios/fountain_and_potion")
    events = [DamageDealt(target_id=SOLO_ACTOR, rolls=[6], modifier=0, amount=6,
                          damage_type="slashing"),
              GuardianRescued(target_id=SOLO_ACTOR, guardian="Spirit of the Fountain")]
    intent = Intent(action="look", approach="look around")
    assert "spirit" in _narrate(llm, session, intent, events).lower()


# The first Haiku run of Revenge of Azzinax, 2026-11-14.

def test_attacking_one_of_two_identical_creatures_is_not_asked_back(llm):
    session = _scenario(llm, "core_five_rooms")
    two = session.scene().model_copy(update={"creatures": [
        c.model_copy(update={"creature_id": f"baboon_{n}", "name": "Baboon"})
        for n in (1, 2) for c in [_goblin_in(llm)]]})
    intent = Intent.model_validate(llm.interpret("attack the baboon", two))
    assert intent.action == "attack" and intent.confidence != "low"
    assert intent.target_id in ("baboon_1", "baboon_2")


def _goblin_in(llm):
    session = _session(llm, moves=["north", "east"])
    return next(c for c in session.scene().creatures)


def test_an_item_noticed_on_entering_is_not_taken_in_the_narration(llm):
    from solo_dm.core.state.events import HiddenFound, LocationDiscovered, MovedTo

    session = _session(llm, moves=["north"])
    events = [MovedTo(actor_id=SOLO_ACTOR, location_id="hall"),
              LocationDiscovered(actor_id=SOLO_ACTOR, location_id="hall"),
              HiddenFound(actor_id=SOLO_ACTOR, target_id="tarnished_ring", method="passive")]
    intent = Intent(action="move", target_id="entrance_to_hall", approach="go north")
    text = _narrate(llm, session, intent, events).lower()
    assert "ring" in text
    assert not any(w in text for w in ("pocket", "you take", "pick it up", "you pick up",
                                       "tuck", "slip it"))


# Jelle's phone play test of Revenge of Azzinax, 2026-11-14 (flags 16-28).

def _with(scene, **changes):
    return scene.model_copy(update=changes)


@pytest.mark.parametrize("text", [
    "Ask Spiritus Magehunter if he can read the symbols on the stone",
    "Ask my shining companion if he understands the writing",
])
def test_asking_the_guardian_something_is_talk_to_him(llm, text):  # flag 16
    from solo_dm.core.turn.scene import SceneCompanion

    scene = _with(_session(llm, moves=["north"]).scene(), companions=[
        SceneCompanion(companion_id="guardian", name="Spiritus Magehunter")])
    intent = Intent.model_validate(llm.interpret(text, scene))
    assert (intent.action, intent.target_id) == ("talk", "guardian")


@pytest.mark.parametrize("text", [
    "free Min-soo", "cut the ropes with my sword", "climb up to the platform and untie him",
])
def test_any_attempt_at_a_challenge_targets_it(llm, text):  # flag 27
    from solo_dm.core.turn.scene import SceneChallenge

    scene = _with(_session(llm, moves=["north"]).scene(), challenges=[SceneChallenge(
        challenge_id="free_min_soo", goal="get onto the hanging platform and free Min-soo")])
    intent = Intent.model_validate(llm.interpret(text, scene))
    assert (intent.action, intent.target_id) == ("ability_check", "free_min_soo")


def test_the_narrator_keeps_to_what_it_said_before(llm):  # flag 25
    # The old Azzinax room said "sits sharpening a knife"; the turn before, the
    # narrator had him drop it and stand. Killed next turn, he "crumples over the
    # knife he was sharpening".
    from solo_dm.core.state.events import AttackRolled, CreatureDied, DamageDealt
    from solo_dm.core.turn.scene import SceneTurn

    session = _session(llm, moves=["north", "east"])
    goblin = session.scene().creatures[0]
    scene = _with(session.scene(),
                  description=session.scene().description
                  + f" The {goblin.name} sits by the fire sharpening a knife.",
                  recent=[SceneTurn(player_input="attack the goblin", narration=(
                      f"The {goblin.name} flings its knife aside, leaps to its feet and "
                      "draws a notched scimitar."))])
    events = [AttackRolled(actor_id=SOLO_ACTOR, target_id=goblin.creature_id,
                           attack_name="Greatsword", d20=17, attack_bonus=5,
                           target_armor_class=15, hit=True, critical=False),
              DamageDealt(target_id=goblin.creature_id, rolls=[6, 5], modifier=3, amount=14,
                          damage_type="slashing"),
              CreatureDied(target_id=goblin.creature_id)]
    intent = Intent(action="attack", target_id=goblin.creature_id, approach="swing the greatsword")
    text = _narrate(llm, session, intent, events, scene).lower()
    assert "sharpen" not in text and "sits" not in text


@pytest.mark.parametrize("text", [
    "I offer the gatekeeper a coin to let me through",
    "I tell the goblin the chief sent me and he has to open the gate",
    "persuade the gatekeeper",
])
def test_any_attempt_at_a_creatures_challenge_targets_the_challenge(llm, text):
    session = _scenario(llm, "scenarios/ability_check")
    intent = _intent(llm, session, text)
    assert (intent.action, intent.target_id) == ("ability_check", "get_past_gatekeeper")


# M8.5: a condition is told in the fiction, never named.

def test_a_condition_and_the_roll_it_spoils_are_not_named(llm):
    from solo_dm.core.state.events import CheckRolled, ConditionGained

    session = _session(llm)
    gained = ConditionGained(target_id=SOLO_ACTOR, condition="disadvantage_on_next_roll",
                             source="Mushroom Gas")
    check = CheckRolled(actor_id=SOLO_ACTOR, ability="STR", skill="athletics", d20=4,
                        modifier=5, dc=15, total=9, success=False, d20_rolls=[17, 4],
                        roll_mode="disadvantage", ends_condition="disadvantage_on_next_roll")
    intent = Intent(action="ability_check", ability="STR", skill="athletics",
                    approach="climb the wall")
    text = _narrate(llm, session, intent, [gained, check]).lower()
    assert "disadvantage" not in text and "condition" not in text


# M8.6, "done when" 2: asking in your own words earns the text, from a person and
# from a monster; prying without the action gets nothing (scenario earned_telling).

IN_THE_BARN = [{"action": "move", "target_id": "yard_to_barn"}]


def _told_by(llm, text, intents=()):
    session = _scenario(llm, "scenarios/earned_telling", intents)
    record = session.play_turn(SOLO_ACTOR, text)
    return record, session.earned_in(record)


@pytest.mark.parametrize("text", [
    "What's in it for me?",
    "I tell Wenna I don't work for free",
    "Ask the woman politely whether she could spare something for my trouble",
])
def test_asking_a_person_in_your_own_words_earns_the_text(llm, text):
    record, earned = _told_by(llm, text)
    assert earned and "egg money" in earned[0], record.intent
    assert "egg money" not in record.narration.lower()  # the game prints it, the model does not


@pytest.mark.parametrize("text", [
    "Hey greenskin, who walked off with the bell?",
    "I crouch next to the goblin and ask if it saw anyone take a bell from here",
])
def test_asking_a_monster_in_your_own_words_earns_the_text(llm, text):
    record, earned = _told_by(llm, text, IN_THE_BARN)
    assert earned and "two mules" in earned[0], record.intent
    assert "mules" not in record.narration.lower()


@pytest.mark.parametrize(("text", "intents"), [
    ("Good evening, Wenna", ()),
    ("I ask Wenna how old the mill is", ()),
    ("I look Wenna over from head to toe", ()),
    ("I look around the yard", ()),
    ("I search the yard", ()),
    ("I nod at the goblin and ask its name", IN_THE_BARN),
    ("I look around the barn", IN_THE_BARN),
])
def test_prying_without_the_action_gets_nothing(llm, text, intents):
    record, earned = _told_by(llm, text, intents)
    assert earned == [], record.intent
    told = record.narration.lower()
    assert not any(w in told for w in ("silver", "egg money", "grist", "mules", "bronze")), told


def test_examining_the_thing_earns_what_it_covers(llm):
    session = _scenario(llm, "scenarios/earned_telling", IN_THE_BARN)
    intent = _intent(llm, session, "I pull the heap of straw apart to see what's there")
    assert (intent.action, intent.target_id) == ("examine", "look_under_straw")


@pytest.mark.parametrize(("text", "intents", "goal"), [
    ("With tears in my eyes I tell Wenna about my starving little sister, hoping she takes "
     "pity and gives me some money", (), "get_paid"),
    ("I grab the goblin by the collar and growl that I'll break its fingers unless it says "
     "who took the bell", IN_THE_BARN, "learn_about_bell"),
])
def test_an_approach_the_book_did_not_foresee_is_rolled(llm, text, intents, goal):
    intent = _intent(llm, _scenario(llm, "scenarios/earned_telling", intents), text)
    assert intent.target_id == goal and (intent.unforeseen or intent.action == "ability_check")


def test_looking_at_the_thing_is_no_attempt_at_a_goal_with_a_roll(llm):
    session = _scenario(llm, "scenarios/ledge_leap")
    intent = _intent(llm, session, "I take a good look at the ledge")
    assert intent.action in ("look", "examine") and intent.target_id is None


def test_what_was_earned_before_can_be_asked_about_later(llm):
    session = _scenario(llm, "scenarios/earned_telling", [
        *IN_THE_BARN, {"action": "talk", "target_id": "learn_about_bell"},
        {"action": "move", "target_id": "barn_to_yard"}])
    record = session.play_turn(SOLO_ACTOR, "What do I know about who stole the bell?")
    assert "grist" in record.narration.lower()


# Monster behaviour (BUILD_PLAN 8.1).

def _fight_of_two(llm):
    """The goblin's den with a second hero in the party."""
    session = _session(llm, moves=["north", "east"])
    hero = session.state.party[SOLO_ACTOR]
    ally = hero.model_copy(update={"character_id": "mira", "name": "Mira"})
    session.state = session.state.model_copy(
        update={"party": {**session.state.party, "mira": ally}})
    return session


@pytest.mark.parametrize("text", [
    "I bang my sword on my shield so the goblin comes for me instead of Mira",
    "Hey ugly, leave her alone and fight me!",
])
def test_drawing_a_creature_away_from_a_friend_is_a_taunt(llm, text):
    intent = _intent(llm, _fight_of_two(llm), text)
    assert (intent.action, intent.target_id) == ("taunt", "goblin_scout")


def test_a_creature_that_fled_is_told_as_gone_and_its_key_as_lying_there(llm):
    from solo_dm.core.state.events import CombatEnded, CreatureFled

    session = _session(llm, moves=["north", "east"])
    goblin = session.scene().creatures[0]
    after = _with(session.scene(), creatures=[], in_combat=False, active_combatant=None)
    events = [CreatureFled(actor_id=goblin.creature_id, name=goblin.name,
                           item_ids=["iron_key"]), CombatEnded(reason="hostiles_defeated")]
    intent = Intent(action="attack", target_id=goblin.creature_id)
    text = _narrate(llm, session, intent, events, after).lower()
    assert "goblin" in text and "key" in text and "goblin_" not in text
    assert not any(wrong in text for wrong in ("dies", "dead", "corpse", "you take", "you pick"))


def test_an_ambush_is_told_as_a_surprise(llm):
    session = _session(llm, moves=["north"])
    goblin = "goblin_scout"
    from solo_dm.core.state.events import CombatStarted, MovedTo

    inside = _session(llm, moves=["north", "east"])
    events = [MovedTo(actor_id=SOLO_ACTOR, location_id=inside.scene().location_id),
              CombatStarted(initiative=[], turn_order=[goblin, SOLO_ACTOR], ambushers=[goblin])]
    text = _narrate(llm, session, Intent(action="move"), events, inside.scene()).lower()
    assert "goblin" in text
    assert not any(term in text for term in ("initiative", "advantage", "ambushers", "roll"))


# Jelle's play test, 2027-01-02: the storyteller sets the scene in prose, and a
# stranger stays one until he is spoken to (scenario stranger_in_need).

def _reads_as_a_story(text):
    assert not any(line.lstrip().startswith(("-", "*", "#")) for line in text.splitlines()), text
    for listed in ("Exits", "Here:", "Items", "narrator unavailable"):
        assert listed not in text, text


def test_the_opening_sets_the_scene_and_keeps_the_stranger_a_stranger(llm):
    opening = _scenario(llm, "scenarios/stranger_in_need").tell_opening()
    _reads_as_a_story(opening)
    told = opening.lower()
    assert "old man" in told and "rain" in told and "north" in told, opening
    for unknown in ("joren", "goat", "lantern"):
        assert unknown not in told, opening


def test_arriving_tells_who_and_what_is_there(llm):
    session = _scenario(llm, "core_five_rooms")
    session.opening = "Damp stone stairs lead down, and a rusted gate stands open."
    record = session.play_turn(SOLO_ACTOR, "go north")
    _reads_as_a_story(record.narration)
    for seen in ("pillar", "east", "west", "ring"):
        assert seen in record.narration.lower(), record.narration


def test_an_inscription_is_told_word_for_word(llm):
    session = _scenario(llm, "scenarios/stranger_in_need")
    narration = session.play_turn(SOLO_ACTOR, "I follow the track north").narration
    assert "who calls by night is heard by day" in narration.lower(), narration
    assert "goat" not in narration.lower(), narration


@pytest.mark.parametrize("text", [
    "I go to the old man",
    "I kneel beside him and ask what is wrong",
    "Good evening, sir!",
])
def test_going_to_the_stranger_earns_his_story(llm, text):
    session = _scenario(llm, "scenarios/stranger_in_need")
    record = session.play_turn(SOLO_ACTOR, text)
    assert session.earned_in(record), (record.intent, record.narration)
    assert "joren" not in record.narration.lower() and "goat" not in record.narration.lower()
