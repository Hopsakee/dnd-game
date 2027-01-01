"""M8.6 (plan 8.3): read aloud, earned, never told. A challenge without a roll
is earned by the action it names; another approach gets one roll; the narrator
gets a chosen list of fields that holds no goal, id, flag or DC.

The test Fighter: CHA 10, so a CHA check is the bare d20."""

import pytest
from pydantic import ValidationError

from solo_dm.core.adventure.initial_state import initial_state
from solo_dm.core.state.apply import apply_events
from solo_dm.core.state.events import event_types
from solo_dm.core.turn.intent import Intent
from solo_dm.core.turn.outcome import TOLD, earned_now
from solo_dm.core.turn.resolve import resolve_intent
from solo_dm.core.turn.scene import build_scene, earned_texts
from solo_dm.core.turn.session import GameSession, describe_intent

from ..fakes import FixedDice, ScriptedLLM
from .adventure_fixture import ADVENTURE as BASE
from .adventure_fixture import BESTIARY, tiny_adventure
from .builders import fighter

SECRET = "The keeper whispers: the amulet hangs behind the altar."
ASK = {"id": "goal_ask_amulet", "goal": "learn from the keeper where the amulet hangs",
       "by": "talk", "on_success": {"set_flag": "flag_amulet_told", "reveals": SECRET}}
DUST = "Under the dust a date is scratched: the year of the flood."
EXAMINE = {"id": "goal_read_date", "goal": "read the date under the dust", "by": "examine",
           "on_success": {"set_flag": "flag_date_read", "reveals": DUST}}
HALL = {**BASE["locations"][0], "checks": [EXAMINE]}


def adventure(attitude="indifferent", **ask):
    return tiny_adventure(
        locations=[HALL, *BASE["locations"][1:]],
        entities=[{"id": "keeper", "srd_ref": "goblin_warrior", "name": "Osk", "location": "hall",
                   "attitude": attitude, "checks": [{**ASK, **ask}]}])


def start(adv):
    return initial_state(adv, [fighter()], BESTIARY)


def act(adv, state, faces=(), **intent):
    resolution = resolve_intent(state, adv, "hero", Intent(**intent), FixedDice(list(faces)))
    return resolution, apply_events(state, resolution.events)


TALK = {"action": "talk", "target_id": "goal_ask_amulet"}
STORY = {"action": "talk", "target_id": "goal_ask_amulet", "unforeseen": True, "ability": "CHA",
         "skill": "persuasion", "task_category": "medium"}


# The schema

@pytest.mark.parametrize(("change", "why"), [
    ({"by": None}, "either an ability"),
    ({"ability": "CHA"}, "either an ability"),
    ({"dc": 12}, "has no roll"),
    ({"by": "shout"}, "talk"),
])
def test_a_challenge_is_rolled_or_earned_by_an_action(change, why):
    with pytest.raises(ValidationError, match=why):
        adventure(**change)


def test_a_revealing_challenge_has_a_flag_of_its_own():
    with pytest.raises(ValidationError, match="must be set by nothing else"):
        adventure(on_success={"set_flag": "got_amulet", "reveals": SECRET})


def test_a_person_has_their_own_name():
    assert start(adventure()).creatures["keeper"].name == "Osk"


# Earning it

def test_the_action_earns_it_without_a_roll():
    adv = adventure()
    resolution, after = act(adv, start(adv), **TALK)
    assert [e.type for e in resolution.events] == ["quest_flag_set"]
    assert earned_now(resolution.events, adv) == [SECRET]
    assert build_scene(after, adv).challenges[0].challenge_id == "goal_read_date"  # one left


@pytest.mark.parametrize("action", ["search", "examine", "look", "take"])
def test_another_action_earns_nothing(action):
    adv = adventure()
    resolution, after = act(adv, start(adv), action=action, target_id="goal_ask_amulet")
    assert earned_now(resolution.events, adv) == [] and after.quest_flags == ()


def test_plain_talk_with_the_same_creature_earns_nothing():
    adv = adventure()
    resolution, _ = act(adv, start(adv), action="talk", target_id="keeper")
    assert resolution.events == [] and resolution.blocked is None


def test_talking_at_a_challenge_with_a_roll_rolls_it():
    adv = adventure(by=None, ability="CHA", skill="persuasion", dc=12)
    resolution, _ = act(adv, start(adv), [12], **TALK)
    assert [e.type for e in resolution.events] == ["check_rolled", "quest_flag_set"]
    resolution, after = act(adv, start(adv), action="look", target_id="goal_ask_amulet")
    assert resolution.events == []  # looking is no attempt


# The approach the book did not foresee

def test_an_unforeseen_approach_is_rolled_and_gives_what_the_goal_gives():
    adv = adventure()
    resolution, _ = act(adv, start(adv), [15], **STORY)  # medium 15, indifferent +0
    assert [e.type for e in resolution.events] == [
        "check_rolled", "unforeseen_tried", "quest_flag_set"]
    assert resolution.events[0].dc == 15
    assert earned_now(resolution.events, adv) == [SECRET]


def test_one_unforeseen_try_per_goal_and_the_books_own_way_stays_open():
    adv = adventure()
    resolution, after = act(adv, start(adv), [14], **STORY)
    assert earned_now(resolution.events, adv) == []
    again, _ = act(adv, after, **{**STORY, "action": "ability_check", "skill": "intimidation"})
    assert again.blocked is not None and again.events == []
    assert "amulet" not in again.blocked
    asked, _ = act(adv, after, **TALK)
    assert earned_now(asked.events, adv) == [SECRET]


def test_a_check_at_a_goal_without_a_roll_is_an_unforeseen_try():
    adv = adventure(attitude="friendly")
    resolution, _ = act(adv, start(adv), [10], **{**STORY, "action": "ability_check",
                                                  "unforeseen": False})
    assert resolution.events[0].dc == 10  # medium 15, friendly -5
    assert "unforeseen_tried" in [e.type for e in resolution.events]


def test_an_unforeseen_try_without_an_ability_is_sent_back_to_the_model():
    with pytest.raises(ValidationError, match="ability"):
        Intent(action="talk", target_id="goal_ask_amulet", unforeseen=True)


# What the narrator gets

def test_every_event_has_a_decision_on_what_the_narrator_is_told():
    assert set(TOLD) == set(event_types())
    for name, fields in TOLD.items():
        assert set(fields or ()) <= set(event_types()[name].model_fields), name
        assert not {"dc", "flag", "challenge_id", "target_armor_class"} & set(fields or ()), name


@pytest.mark.parametrize("intent", [
    TALK, STORY, {**TALK, "action": "search"}, {"action": "examine", "target_id": "keeper"}])
def test_no_goal_id_flag_or_interpreter_words_reach_the_narrator(intent):
    adv = adventure()
    llm = ScriptedLLM([{**intent, "approach": "APPROACH amulet", "lore_query": "LOREQUERY"}])
    session = GameSession(adv, start(adv), llm, FixedDice([3]))
    session.play_turn("hero", "my own words")
    outcome, scene = llm.narrated[0]
    sent = outcome.model_dump_json() + scene.model_dump_json()
    for hidden in ("goal_", "flag_amulet", "flag_date", "learn from the keeper", "read the date",
                   "APPROACH", "LOREQUERY", '"dc"', DUST):
        assert hidden not in sent, hidden
    assert SECRET not in sent  # the game prints it; the narrator hears that it follows
    assert ('"text_follows":true' in sent) == (intent is TALK)
    assert outcome.target_id == "keeper" and outcome.player_input == "my own words"


def test_an_earned_text_is_known_where_it_was_earned_or_when_asked_about():
    adv = adventure()
    _, state = act(adv, start(adv), **TALK)
    assert earned_texts(state, adv) == [SECRET]
    away = state.model_copy(update={"party_location": "den"})
    assert earned_texts(away, adv) == []
    llm = ScriptedLLM([{"action": "look"}, {"action": "look", "lore_query": "amulet"}])
    session = GameSession(adv, away, llm, FixedDice([]))
    session.play_turn("hero", "look around")
    session.play_turn("hero", "what do I know about the amulet?")
    assert [scene.known for _, scene in llm.narrated] == [[], [SECRET]]


def test_the_question_back_never_names_a_goal():
    adv = adventure()
    scene = build_scene(start(adv), adv)
    for intent in (TALK, {"action": "examine", "target_id": "goal_read_date"}, STORY):
        asked = describe_intent(Intent(**intent), scene)
        assert "amulet" not in asked and "date" not in asked
    assert describe_intent(Intent(**TALK), scene) == "talk to Osk"
