"""Terminal harness behaviour found in play-testing (plan 5.1)."""

from tests.playthroughs.test_playthroughs import play


def test_entering_a_room_shows_it_without_look():
    _, _, _, text = play("core_five_rooms", ["go north"])
    after_move = " ".join(text.split("You enter the Pillared Hall.", 1)[1].split())
    assert after_move.count("Four cracked pillars hold up a low ceiling.") == 1
    assert "go south (Mossy Entrance) · go east" in after_move
    assert "Exits:" not in after_move


def test_a_turn_without_moving_does_not_repeat_the_room():
    _, _, _, text = play("core_five_rooms", ["attack nothing"])
    assert text.count("Damp stone stairs lead down") == 1


def test_a_search_does_not_show_its_dc():
    # The DC differs between "something is hidden here" and "nothing is", so
    # showing it would give the answer away.
    _, _, _, text = play("core_five_rooms", ["search", "go north", "go west", "search"])
    assert "DC" not in text


def _game(llm, spend=None):
    import io

    from rich.console import Console

    from solo_dm.composition_root import build_terminal_game
    from solo_dm.infrastructure.dice.seeded_dice import SeededDice

    output = io.StringIO()
    game = build_terminal_game("core_five_rooms", SeededDice(0), llm,
                               Console(file=output, width=100), spend=spend)
    return game, output


def test_an_unreachable_model_costs_the_player_nothing_but_a_retry():
    from solo_dm.infrastructure.llm.cost_log import LLMUnavailable
    from solo_dm.infrastructure.llm.fake_llm import FakeLLM

    class Unreachable(FakeLLM):
        def interpret(self, *args, **kwargs):
            raise LLMUnavailable("broker unreachable")

    game, output = _game(Unreachable())
    assert game.handle("go north") is True
    assert "broker unreachable" in output.getvalue() and "try again" in output.getvalue()
    assert game.session.state.turn_number == 0 and game.session.turns == []


def test_cost_shows_this_sessions_model_spend():
    from solo_dm.infrastructure.llm.fake_llm import FakeLLM

    game, output = _game(FakeLLM(), spend=lambda: 0.01234)
    game.handle("cost")
    assert "This session: $0.0123" in output.getvalue()


def test_quitting_reports_the_sessions_spend():
    from solo_dm.infrastructure.llm.fake_llm import FakeLLM

    game, output = _game(FakeLLM(), spend=lambda: 0.5)
    game.run(lambda: "quit")
    assert output.getvalue().rstrip().endswith("This session: $0.5000 in model calls.")


def test_with_the_fake_model_there_is_no_spend_to_show():
    from solo_dm.infrastructure.llm.fake_llm import FakeLLM

    game, output = _game(FakeLLM())
    game.handle("cost")
    assert "no model cost" in output.getvalue()


def test_inventory_and_i_are_the_inv_command_and_show_what_is_worn_and_wielded():
    # Play-test flag 4 (2026-11-13): "inventory" went to the model and came back
    # as "the moment doesn't offer a clear way to do it".
    from solo_dm.infrastructure.llm.fake_llm import FakeLLM

    for command in ("inv", "inventory", "i"):
        game, output = _game(FakeLLM())
        game.handle(command)
        assert output.getvalue().strip() == (
            "Fighter: wears Chain Mail (AC 17), wields Greatsword; pack: Coins (18 gp)"
        )
        assert game.session.turns == []


# Jelle's second M3 play test, 2026-11-13 (playtest-flags.md 8-11).

def test_the_room_view_names_what_can_be_sensed_from_next_door():
    _, _, _, text = play("core_five_rooms", ["go north"])
    after_move = " ".join(text.split("You enter the Pillared Hall.", 1)[1].split())
    assert "From the way east you notice woodsmoke" in after_move


def test_short_commands_expand_before_the_model_sees_them():
    from solo_dm.infrastructure.llm.fake_llm import FakeLLM

    seen = []

    class Recording(FakeLLM):
        def interpret(self, player_input, scene, previous_error=None):
            seen.append(player_input)
            return super().interpret(player_input, scene, previous_error)

    game, _ = _game(Recording())
    for line in ("n", "e", "a", "a goblin"):
        game.handle(line)
    assert seen[:4] == ["go north", "go east", "attack", "attack goblin"]


def test_in_combat_the_terminal_says_whose_turn_it_is():
    _, _, _, text = play("core_five_rooms", ["go north", "go east"])
    assert text.rstrip().endswith("Your turn.")


def test_the_inventory_calls_what_you_carry_your_pack():
    from solo_dm.infrastructure.llm.fake_llm import FakeLLM

    game, output = _game(FakeLLM())
    game.handle("i")
    assert output.getvalue().strip() == (
        "Fighter: wears Chain Mail (AC 17), wields Greatsword; pack: Coins (18 gp)"
    )
