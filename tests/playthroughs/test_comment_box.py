"""The comment box gives nothing away (Jelle, PR #34): in games played at random,
every text it offers was on one of the player's screens before."""

import html
import random

import pytest
from fasthtml.common import to_xml

from solo_dm.composition_root import PROJECT_ROOT, SOLO_ACTOR, build_session
from solo_dm.core.turn.player_view import place_in_prose, quick_actions
from solo_dm.infrastructure.adventures.yaml_adventure_source import YamlAdventureSource
from solo_dm.infrastructure.dice.seeded_dice import SeededDice
from solo_dm.infrastructure.llm.fake_llm import FakeLLM
from solo_dm.infrastructure.web.app import (
    BUILT_IN,
    character_sheet,
    inventory_view,
    status_line,
    turn_entry,
)

SCENARIOS = [a for a in YamlAdventureSource(PROJECT_ROOT / "adventures").available()
             if a.startswith("scenarios/")]
GAMES, TURNS = 4, 25


def _plain(*parts) -> str:
    return " ".join(html.unescape(" ".join(to_xml(p) for p in parts)).split()).lower()


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_every_text_on_offer_was_on_a_screen(scenario):
    offered = 0
    for seed in range(GAMES):
        chance = random.Random(seed)
        session = build_session(scenario, SeededDice(seed), FakeLLM())
        seen = ""
        for _ in range(TURNS):
            scene = session.scene()
            seen += _plain(status_line(scene), place_in_prose(scene), inventory_view(scene),
                           *map(character_sheet, session.state.party.values()))
            for text in session.shown_texts():
                assert " ".join(text.text.split()).lower() in seen, (text.source, text.told_as)
                offered += 1
            if session.state.outcome != "playing":
                break
            lines = [*quick_actions(scene), *BUILT_IN[:2]]
            lines += [f"greet {c.name}" for c in scene.creatures]
            lines += [f"talk {c.goal}" for c in scene.challenges]
            lines += [f"examine {c.goal}" for c in scene.challenges]
            turn = session.play_turn(SOLO_ACTOR, chance.choice(lines))
            seen += _plain(turn_entry(turn, session.earned_in(turn)))
    assert offered > GAMES


def test_an_item_can_be_commented_on_in_full_once_it_is_in_the_pack():
    session = build_session("core_five_rooms", SeededDice(0), FakeLLM())
    item = next(i for i in session.adventure.items
                if i.description and not (i.coins or i.weapon))
    state = session.state
    session.state = state.model_copy(update={
        "items_on_floor": {**state.items_on_floor, item.id: state.party_location},
        "items_carried": {k: v for k, v in state.items_carried.items() if k != item.id},
        "hidden_unfound": tuple(h for h in state.hidden_unfound if h != item.id)})
    assert item.description.strip() not in {t.text for t in session.shown_texts()}
    session.play_turn(SOLO_ACTOR, f"take {item.name}")
    assert item.description.strip() in {t.text for t in session.shown_texts()}
