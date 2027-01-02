"""M8.6, "done when" 1: in a scripted playthrough no earned text reaches the
narrator or the player's screens before the action that earns it; after it the
player reads it word for word, once."""

import html
import io

from rich.console import Console

from solo_dm.composition_root import build_terminal_game
from solo_dm.infrastructure.llm.fake_llm import FakeLLM
from tests.fakes import FixedDice
from tests.infrastructure.test_web_app import HTMX, web

ADVENTURE = "scenarios/earned_telling"
PAY = "It is all the egg money."
THIEF = "Old Grist did it, with a cart and two mules."
STRAW = "lies the rim of a bronze bell"
EARNED = (PAY, THIEF, STRAW)
# What only the interpreter may see: goals, challenge ids and flags.
UNTOLD = ("payment for helping", "who stole the bell", "what the heap of straw covers", "get_paid",
          "learn_about_bell", "look_under_straw", "pay_offered", "thief_named", "straw_lifted",
          '"dc"')
# Each line, and the text it earns.
LINES = [
    ("look around the yard", None),
    ("greet Wenna", None),
    ("search", None),  # prying is not asking
    ("persuade Wenna", None),  # an unforeseen try: the dice below fail it
    ("persuade Wenna again", None),  # and there is only one
    ("ask Wenna about payment", PAY),
    ("take silver", None),
    ("go north", None),
    ("search", None),
    ("greet the goblin", None),
    ("ask the goblin who stole it", THIEF),
    ("examine the straw", STRAW),
    ("take bell", None),
]
DICE = [5, 2, 5]  # the yard's search, the persuasion, the barn's search


class WatchedLLM(FakeLLM):
    """FakeLLM that keeps everything the narrator was handed, per turn."""

    def __init__(self):
        self.sent: list[str] = []

    def narrate(self, outcome, scene):
        self.sent.append(outcome.model_dump_json() + scene.model_dump_json())
        return super().narrate(outcome, scene)


def test_no_earned_text_gets_out_before_its_action():
    llm, screen = WatchedLLM(), io.StringIO()
    game = build_terminal_game(ADVENTURE, FixedDice(DICE), llm, Console(file=screen, width=500))
    earned: set[str] = set()
    for line, earns in LINES:
        game.handle(line)
        if earns:
            earned.add(earns)
        for text in EARNED:
            assert (text in screen.getvalue()) == (text in earned), (line, text)
            if text not in earned or text == earns:  # the game prints it, not the model
                assert text not in llm.sent[-1], (line, text)
        for untold in UNTOLD:
            assert untold not in llm.sent[-1], (line, untold)
            assert untold not in screen.getvalue(), (line, untold)
    assert game.session.state.outcome == "won"
    assert len(llm.sent) == len(LINES)  # every line was a turn, so every one was watched
    assert all(screen.getvalue().count(text) == 1 for text in EARNED)


def test_the_silver_is_not_on_the_item_list_until_it_is_earned():
    # How it came out in the play test of 2026-12-31: on the list, and so a button.
    screen = io.StringIO()
    game = build_terminal_game(ADVENTURE, FixedDice([]), FakeLLM(), Console(file=screen, width=500))
    game.handle("look")
    assert "Silver" not in screen.getvalue()
    assert "Here: Wenna (stands by the water wheel, wringing her hands)" in screen.getvalue()
    game.handle("ask Wenna about payment")
    game.handle("look")
    assert "Items: Wenna's Silver" in screen.getvalue()


def test_the_web_app_shows_an_earned_text_with_its_turn_and_again_after_a_reload(tmp_path):
    client = web(tmp_path)
    page = client.post("/campaigns", data={"adventure": ADVENTURE}, follow_redirects=True)
    assert PAY not in html.unescape(page.text)
    turn = client.post("/play/1", data={"line": "ask Wenna about payment"}, headers=HTMX)
    # Once in the story; the comment box under it offers every text read so far.
    for told in (turn.text, client.get("/play/1").text):
        story, comment_box = html.unescape(told).split('class="comment-box"')
        assert story.count(PAY) == 1 and PAY in comment_box
