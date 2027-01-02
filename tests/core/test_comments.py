"""Spoiler-free comments (Jelle, PR #34): only texts the player has read are
offered, and each says which category the converter gave it."""

from solo_dm.core.state.apply import apply_events
from solo_dm.core.turn.intent import Intent
from solo_dm.core.turn.resolve import resolve_intent
from solo_dm.core.turn.session import GameSession

from ..fakes import FixedDice, ScriptedLLM
from .test_earned import DUST, SECRET, TALK, adventure, start


def session(**given):
    adv = adventure()
    return GameSession(adv, given.get("state") or start(adv), ScriptedLLM([TALK]), FixedDice([]))


def told(game):
    return {t.text: t.told_as for t in game.shown_texts()}


def test_only_what_the_player_has_read_is_offered():
    game = session()
    before = told(game)
    assert before[game.adventure.location("hall").description.strip()] == "read_aloud"
    assert before["Osk"] == "read_aloud"
    assert not {SECRET, DUST} & set(before)
    den = game.adventure.location("den")
    assert not {den.name, den.description.strip()} & set(before)

    game.play_turn("hero", "where is the amulet?")
    after = told(game)
    assert after[SECRET] == "earned" and after["narration 1"] == "narrated"
    assert DUST not in after


def test_an_earned_text_stays_on_offer_in_the_next_room():
    adv = adventure()
    state = start(adv)
    state = apply_events(state, resolve_intent(state, adv, "hero", Intent(**TALK),
                                               FixedDice([])).events)
    game = session(state=state.model_copy(update={"party_location": "den"}))
    assert SECRET in told(game) and "Osk" not in told(game)


def test_a_comment_holds_the_text_and_where_it_comes_from():
    game = session()
    text = next(t for t in game.shown_texts() if t.text == "Osk")
    comment = game.comment_on(text, "earned", "he should be a stranger first")
    assert (comment.source, comment.at, comment.told_as, comment.should_be) == (
        "keeper", "hall", "read_aloud", "earned")
