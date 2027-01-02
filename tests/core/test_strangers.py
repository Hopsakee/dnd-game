"""A place told as a story (Jelle, 2027-01-02): a stranger has no name until he says
it, tells his trouble to whoever speaks to him, and no list is read out."""

import pytest
from pydantic import ValidationError

from solo_dm.core.ports import LoreSnippet
from solo_dm.core.turn.player_view import place_in_prose, quick_actions
from solo_dm.core.turn.scene import build_scene
from solo_dm.core.turn.session import GameSession

from ..fakes import FixedDice, ScriptedLLM
from .adventure_fixture import ADVENTURE as BASE
from .adventure_fixture import tiny_adventure
from .test_earned import act, start

PLEA = '"Osk," he says. "My lamp is gone."'
TELL = {"id": "hear_osk", "goal": "learn his trouble", "by": "talk", "unasked": True,
        "on_success": {"set_flag": "osk_heard", "tells_name": True, "reveals": PLEA}}
LAMP = {"id": "lamp", "name": "Osk's Lamp", "location": "hall",
        "tags": ["lamp"], "requires": {"flags": ["osk_heard"]}}
KEY = {**BASE["items"][0], "location": "hall"}
MAN = {"id": "man", "srd_ref": "goblin_warrior", "name": "Osk", "seen_as": "old man",
       "location": "hall", "attitude": "friendly", "activity": "weeps", "checks": [TELL]}


def adventure(check=None, **man):
    entity = {**MAN, **man} | ({"checks": [{**TELL, **check}]} if check else {})
    return tiny_adventure(entities=[entity], items=[LAMP, KEY, BASE["items"][1]])


class TaggedLore:
    def search(self, query=None, tags=()):
        return [LoreSnippet(topic="lamps", tags=("lamp",), text="Osk's lamp.")
                ] if "lamp" in tags else []


GREET = {"action": "talk", "target_id": "man"}


def test_any_word_to_him_earns_his_plea_and_his_name_once():
    adv = adventure()
    resolution, state = act(adv, start(adv), **GREET)
    assert [e.type for e in resolution.events] == ["quest_flag_set", "creature_named"]
    assert (state.creatures["man"].name, state.creatures["man"].in_a_sentence()) == ("Osk", "Osk")
    assert act(adv, state, **GREET)[0].events == []


@pytest.mark.parametrize("intent", [
    {"action": "talk", "target_id": "ask_price"},
    {"action": "talk", "target_id": "hear_osk"},
    {"action": "ability_check", "target_id": "hear_osk", "unforeseen": True, "ability": "CHA",
     "skill": "persuasion", "task_category": "hard"},
])
def test_his_own_story_comes_first_however_the_words_are_read(intent):
    """Python decides this: no roll, and no answer before the introduction."""
    price = {"id": "ask_price", "goal": "learn what the lamp costs", "by": "talk",
             "on_success": {"set_flag": "price_told", "reveals": "Two silver."}}
    adv = adventure(checks=[price, TELL])
    resolution, state = act(adv, start(adv), **intent)
    assert [e.type for e in resolution.events] == ["quest_flag_set", "creature_named"]
    assert state.quest_flags == ("osk_heard",)
    _, state = act(adv, state, action="talk", target_id="ask_price")
    assert "price_told" in state.quest_flags


def test_he_tells_nothing_to_one_who_attacked_him():
    adv = adventure(attitude="hostile")
    events = act(adv, start(adv), [20, 1], **GREET)[0].events  # only the fight starts
    assert "quest_flag_set" not in [e.type for e in events]


def test_neither_the_storyteller_nor_the_page_knows_more_than_the_hero():
    adv = adventure()
    llm = ScriptedLLM([GREET, {"action": "look"}])
    lore = TaggedLore()  # lore comes with the tags of what is in sight
    session = GameSession(adv, start(adv), llm, FixedDice([]), lore=lore)
    offered = quick_actions(session.scene())
    assert "talk to the old man" in offered and "take Osk's Lamp" not in offered
    session.play_turn("hero", "hello")
    _, scene = llm.narrated[-1]  # the plea is printed below it, so it does not know yet
    assert [c.name for c in scene.creatures] == ["old man"]
    assert [i.name for i in scene.items] == ["Iron Key"]
    assert scene.lore == []
    assert "Osk" not in scene.model_dump_json() + llm.narrated[-1][0].model_dump_json()
    session.play_turn("hero", "look around")
    _, scene = llm.narrated[-1]
    assert [c.name for c in scene.creatures] == ["Osk"] and len(scene.items) == 2
    assert [s.topic for s in scene.lore] == ["lamps"]
    assert {"talk to Osk", "take Osk's Lamp"} <= set(quick_actions(session.scene()))


@pytest.mark.parametrize(("change", "why"), [
    ({"name": None}, "needs a name"),
    ({"checks": []}, "needs a name and a challenge that tells_name"),
    ({"seen_as": None}, "has no seen_as"),
    ({"check": {"by": "examine"}}, "earned by talk"),
    ({"check": {"on_success": {"set_flag": "osk_heard", "tells_name": True}}}, "needs reveals"),
    ({"check": {"on_success": {**TELL["on_success"], "reveals": "Hm."}}}, "not hold the name"),
])
def test_a_stranger_has_a_name_and_a_way_to_learn_it(change, why):
    with pytest.raises(ValidationError, match=why):
        adventure(**change)


def test_the_opening_is_told_once_and_is_the_first_thing_remembered():
    adv, llm = adventure(), ScriptedLLM([{"action": "look"}])
    session = GameSession(adv, start(adv), llm, FixedDice([]))
    assert session.tell_opening() == session.tell_opening() == "narration 1"
    outcome, _ = llm.narrated[0]
    assert (outcome.arrived, outcome.events) == (True, [])
    session.play_turn("hero", "look around")
    outcome, scene = llm.narrated[1]
    assert not outcome.arrived
    assert [(t.player_input, t.narration) for t in scene.recent] == [("", "narration 1")]


def test_only_a_turn_that_ends_elsewhere_is_an_arrival():
    llm = ScriptedLLM([{"action": "move", "target_id": "hall_to_den"}, {"action": "look"}])
    adv = adventure()
    session = GameSession(adv, start(adv), llm, FixedDice([]))
    session.play_turn("hero", "east")
    session.play_turn("hero", "look")
    assert [outcome.arrived for outcome, _ in llm.narrated] == [True, False]


def test_a_place_reads_as_prose():
    adv = adventure()
    scene = build_scene(start(adv), adv)
    text = place_in_prose(scene)
    assert text.endswith("An old man weeps. You see the Iron Key.")

    goblin = scene.creatures[0].model_copy(update={
        "name": "Goblin Warrior", "activity": None, "attitude": "hostile"})
    scene = scene.model_copy(update={"items": [], "creatures": [
        goblin, goblin, goblin.model_copy(update={"at_a_distance": True}),
        goblin.model_copy(update={"name": "Wolf", "alive": False}),
        goblin.model_copy(update={"name": "Osk", "named": True, "alive": False})]})
    assert place_in_prose(scene).endswith(
        "Two goblin warriors are here. A goblin warrior keeps its distance. "
        "A wolf lies dead. Osk lies dead.")
