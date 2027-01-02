"""The web app (plan 5.2): a thin FastHTML + htmx adapter over GameSession. No
game logic here: turns go through the same session as the terminal, and every
screen is drawn from the session's scene and state.

Built with FastHTML(), never fast_app(): fast_app() always adds a route that
serves any .yaml/.txt/... file under the working directory, `..` included
(_FASTHTML skill, lesson 6). Only static/ is served, through Starlette's
StaticFiles, which refuses paths that leave it. htmx and fasthtml.js are
vendored there, so the pages load nothing from a CDN."""

import hashlib
import json
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from fasthtml.common import (
    H1,
    H2,
    A,
    Button,
    Details,
    Div,
    FastHTML,
    Form,
    FtResponse,
    Input,
    Li,
    Link,
    Main,
    Meta,
    Nav,
    Optgroup,
    Option,
    P,
    Pre,
    Script,
    Select,
    Span,
    Summary,
    Table,
    Td,
    Th,
    Title,
    Tr,
    Ul,
)
from starlette.requests import Request
from starlette.responses import FileResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles

from solo_dm.core.ports import CampaignSummary
from solo_dm.core.turn.comments import ShownText
from solo_dm.core.turn.player_view import (
    expand_shortcut,
    place_in_prose,
    quick_actions,
    revealed_map,
)
from solo_dm.core.turn.scene import SceneContext
from solo_dm.core.turn.session import GameSession, TurnRecord
from solo_dm.infrastructure.adventures.yaml_adventure_source import PlayerMapFile
from solo_dm.infrastructure.llm.cost_log import LLMUnavailable
from solo_dm.infrastructure.persistence.sqlite_campaign_store import UnknownCampaign
from solo_dm.infrastructure.web.map_svg import map_svg, player_map_svg

HELP = (
    "Type what you do, or tap a button. Shortcuts: a = attack, n/s/e/w = go north, "
    "south, east, west. Commands: look, inv, hp, map, help, flag <note> (marks the last "
    "turn as wrong). Comment, under the input, also takes a text that is in the "
    "wrong category. The game is saved after every turn."
)


# The kinds of comment: a wrong turn (the flag), or the category a text belongs in.
WRONG = "wrong"
CATEGORIES = {"read_aloud": "should be told right away",
              "earned": "should be earned first",
              "never_told": "should never be told"}
TOLD_AS = {"narrated": "The storyteller, last turn", "read_aloud": "Told right away",
           "earned": "Earned or found"}

BUILT_IN = ("search", "look", "inv", "hp", "map")  # buttons that are always there
SCROLL_DOWN = "window.scrollTo(0, document.body.scrollHeight)"


@dataclass(frozen=True)
class WebServices:
    """What the app needs from the composition root."""

    open_session: Callable[[int], GameSession]
    new_session: Callable[[str], GameSession]
    list_campaigns: Callable[[], list[CampaignSummary]]
    remove_campaign: Callable[[int], None]
    adventures: Callable[[], list[str]]
    cost_report: Callable[[], str]
    actor_id: str
    static: Path
    # The book's player map of an adventure, by its id (after M7); None: none.
    player_map: Callable[[str], PlayerMapFile | None] = field(default=lambda _: None)


def create_web_app(services: WebServices) -> FastHTML:
    app = FastHTML(
        htmx=False, surreal=False, title="solo-dm",
        # The app keeps nothing in the session, so a fresh key per start will do,
        # and FastHTML then writes no .sesskey file into the working directory.
        secret_key=secrets.token_hex(32),
        before=refuse_other_sites,
        hdrs=(Meta(name="viewport", content="width=device-width, initial-scale=1"),
              Script(src="/static/vendor/htmx.min.js"),
              Script(src="/static/vendor/fasthtml.js"),
              Script(src="/static/app.js"),
              Link(rel="stylesheet", href="/static/app.css")),
    )
    app.mount("/static", StaticFiles(directory=services.static), name="static")
    turn_locks: dict[int, threading.Lock] = {}
    guard = threading.Lock()

    def lock_for(campaign_id: int) -> threading.Lock:
        # Two taps at once must not both play turn N+1 of the same campaign.
        with guard:
            return turn_locks.setdefault(campaign_id, threading.Lock())

    def session_or_404(campaign_id: int) -> GameSession | None:
        try:
            return services.open_session(campaign_id)
        except UnknownCampaign:
            return None

    @app.get("/")
    def home():
        campaigns = services.list_campaigns()
        playing = [c for c in campaigns if c.outcome == "playing"]
        items = []
        if playing:
            latest = playing[-1]
            items.append(Li(A(f"Continue: {latest.title} (campaign {latest.campaign_id})",
                              href=f"/play/{latest.campaign_id}")))
        items += [Li(A("Campaigns and a new game", href="/campaigns")),
                  Li(A("Model cost", href="/cost"))]
        return page("solo-dm", H1("solo-dm"), Ul(*items, cls="menu"))

    @app.get("/campaigns")
    def campaigns():
        rows = [Li(A(f"{c.title}", href=f"/play/{c.campaign_id}"),
                   Span(f" campaign {c.campaign_id}, {c.turns} turns, {c.outcome}",
                        cls="muted"),
                   Form(Button("Remove", cls="quick"), method="post",
                        action=f"/campaigns/{c.campaign_id}/remove", cls="remove",
                        hx_post=f"/campaigns/{c.campaign_id}/remove", hx_target="closest li",
                        hx_swap="delete",
                        hx_confirm=f"Remove campaign {c.campaign_id}, {c.title}?"))
                for c in reversed(services.list_campaigns())]
        new = Form(
            Select(*[Option(a, value=a) for a in services.adventures()], name="adventure"),
            Button("New game"),
            method="post", action="/campaigns", cls="row",
        )
        return page("Campaigns", H1("Campaigns"), new,
                    Ul(*rows, cls="menu") if rows else P("No campaigns yet."))

    @app.post("/campaigns")
    def start(adventure: str):
        if adventure not in services.adventures():
            return page("Unknown adventure", P(f"No adventure {adventure!r}."))
        session = services.new_session(adventure)
        return RedirectResponse(f"/play/{session.campaign_id}", status_code=303)

    @app.post("/campaigns/{campaign_id}/remove")
    def remove(campaign_id: int, request: Request):
        try:
            services.remove_campaign(campaign_id)
        except UnknownCampaign:
            return not_found(campaign_id)
        if "HX-Request" not in request.headers:
            return RedirectResponse("/campaigns", status_code=303)
        return ""

    @app.get("/play/{campaign_id}")
    def play(campaign_id: int):
        with lock_for(campaign_id):  # a reload must not pay for a second opening
            session = session_or_404(campaign_id)
            if session is None:
                return not_found(campaign_id)
            log = [P(session.adventure.title, cls="muted"), *opening_entry(session)]
        log += [turn_entry(t, session.earned_in(t)) for t in session.turns]
        return page(
            session.adventure.title,
            campaign_nav(campaign_id, "play"),
            status_line(session.scene()),
            Div(*log, id="log", **{"hx-on::after-settle": SCROLL_DOWN}),
            play_controls(campaign_id, session, services.actor_id),
            Script(SCROLL_DOWN),
        )

    @app.post("/play/{campaign_id}")
    def turn(campaign_id: int, line: str, request: Request):
        with lock_for(campaign_id):
            session = session_or_404(campaign_id)
            if session is None:
                return not_found(campaign_id)
            entries = handle_line(session, services, line.strip())
        if "HX-Request" not in request.headers:  # a plain form post: show the page
            return RedirectResponse(f"/play/{campaign_id}", status_code=303)
        return (*entries,
                status_line(session.scene(), oob=True),
                play_controls(campaign_id, session, services.actor_id, oob=True))

    @app.post("/comment/{campaign_id}")
    def comment(campaign_id: int, kind: str, request: Request, text: str = "", note: str = ""):
        with lock_for(campaign_id):
            session = session_or_404(campaign_id)
            if session is None:
                return not_found(campaign_id)
            answer = take_comment(session, kind, text, note.strip())
        if "HX-Request" not in request.headers:
            return RedirectResponse(f"/play/{campaign_id}", status_code=303)
        return (info("comment", P(answer)),
                play_controls(campaign_id, session, services.actor_id, oob=True))

    @app.get("/character/{campaign_id}")
    def character(campaign_id: int):
        session = session_or_404(campaign_id)
        if session is None:
            return not_found(campaign_id)
        return page("Character", campaign_nav(campaign_id, "character"),
                    *[character_sheet(c) for c in session.state.party.values()])

    @app.get("/inventory/{campaign_id}")
    def inventory(campaign_id: int):
        session = session_or_404(campaign_id)
        if session is None:
            return not_found(campaign_id)
        return page("Inventory", campaign_nav(campaign_id, "inventory"),
                    inventory_view(session.scene()))

    @app.get("/map/{campaign_id}")
    def known_map_page(campaign_id: int):
        session = session_or_404(campaign_id)
        if session is None:
            return not_found(campaign_id)
        return page("Map", campaign_nav(campaign_id, "map"),
                    map_panel(session, services, campaign_id))

    @app.get("/map-image/{campaign_id}")
    def map_image(campaign_id: int):
        session = session_or_404(campaign_id)
        found = services.player_map(session.adventure.id) if session else None
        if found is None:
            return Response("No map image.", status_code=404)
        return FileResponse(found.image, media_type="image/png")

    @app.get("/cost")
    def cost():
        return page("Model cost", H1("Model cost"), Pre(services.cost_report()))

    return app


def refuse_other_sites(req: Request):
    """CSRF guard: a page on another site, opened while on the tailnet, could
    otherwise post turns (and spend on the API key). Browsers say where a request
    comes from in Sec-Fetch-Site; anything but this site is refused. A client
    that sends no such header (curl, tests) is let through."""
    if req.method in ("GET", "HEAD"):
        return None
    if req.headers.get("sec-fetch-site", "same-origin") in ("same-origin", "none"):
        return None
    return Response("Refused: this request came from another site.", status_code=403)


def opening_entry(session: GameSession) -> list:
    """How the story starts. Told on the first visit; when the model does not answer,
    the place in plain words, and the next visit tries again."""
    warning = []
    if session.opening is None and not session.turns:
        try:
            session.tell_opening()
        except LLMUnavailable as unavailable:
            warning = [P(f"No answer from the model ({unavailable}).", cls="warn")]
    if session.opening is None and session.turns:
        return []  # a campaign from before 2027-01-02, or one begun without the model
    return [Div(*warning, P(session.opening or place_in_prose(session.scene()), cls="dm"),
                cls="entry")]


def handle_line(session: GameSession, services: WebServices, line: str) -> list:
    """One input line, as the terminal handles it: built-in commands without the
    model, everything else a turn through the session."""
    if not line:
        return []
    line = expand_shortcut(line)
    command, _, rest = line.partition(" ")
    scene = session.scene()
    builtin = {
        "help": lambda: P(HELP),
        "look": lambda: P(place_in_prose(scene), cls="dm"),
        "inv": lambda: inventory_view(scene),
        "inventory": lambda: inventory_view(scene),
        "i": lambda: inventory_view(scene),
        "hp": lambda: P(", ".join(f"{m.name}: {m.hp}/{m.max_hp} HP" for m in scene.party)),
        "map": lambda: map_panel(session, services, session.campaign_id),
        "save": lambda: P("Saved: the game is stored after every turn."),
        "quit": lambda: P("The game is stored after every turn; just close the page."),
        "cost": lambda: Pre(services.cost_report()),
    }
    if command == "flag":
        return [info(line, P(flag_turn(session, rest)))]
    if command in builtin and not rest:
        return [info(line, builtin[command]())]
    try:
        record = session.play_turn(services.actor_id, line)
    except LLMUnavailable as unavailable:
        return [info(line, P(f"No answer from the model ({unavailable}). "
                             "Nothing happened; try again.", cls="warn"))]
    entries = [turn_entry(record, session.earned_in(record))]
    after = session.scene()
    if after.in_combat and after.active_combatant == services.actor_id:
        entries.append(P("Your turn.", cls="muted"))
    if session.state.outcome != "playing":
        entries.append(P(outcome_text(session.state.outcome), cls="outcome"))
    return entries


def flag_turn(session: GameSession, note: str) -> str:
    if not session.turns:
        return "There is no turn to flag yet."
    session.flag_last_turn(note)
    return "Flagged the last turn."


def text_key(text: ShownText) -> str:
    """Names a text in the page without its id, which can give something away."""
    return hashlib.sha256(f"{text.source}\n{text.text}".encode()).hexdigest()[:12]


def take_comment(session: GameSession, kind: str, key: str, note: str) -> str:
    """Keeps a comment from the box under the input; the answer to show."""
    if kind == WRONG:
        return flag_turn(session, note)
    if kind not in CATEGORIES:
        return "Choose what the comment is."
    text = next((t for t in session.shown_texts() if text_key(t) == key), None)
    if text is None:
        return "Choose the text again: it is not on your screen any more."
    if text.told_as == kind:
        return f"Nothing to note: that is how it was told ({TOLD_AS[kind].lower()})."
    session.comment_on(text, kind, note)
    return f"Noted: this text {CATEGORIES[kind]}."


def comment_box(campaign_id: int, session: GameSession):
    """Two kinds of comment: something went wrong, or a text is in the wrong
    category (spoiler-free, Jelle 2027-01-02). Folded away under the input."""
    groups: dict[str, list] = {}
    for t in session.shown_texts():
        label = " ".join(t.text.split())
        label = label if len(label) <= 70 else label[:69] + "…"
        groups.setdefault(TOLD_AS[t.told_as], []).append(Option(label, value=text_key(t)))
    url = f"/comment/{campaign_id}"
    form = Form(
        Select(Option("Something went wrong in the last turn", value=WRONG),
               Optgroup(*[Option(f"This text {name}", value=kind)
                          for kind, name in CATEGORIES.items()], label="Spoiler-free comment"),
               name="kind", aria_label="What kind of comment?"),
        Select(*[Optgroup(*options, label=label) for label, options in groups.items()],
               name="text", aria_label="Which text?"),
        Input(name="note", placeholder="A note, if you like", autocomplete="off",
              aria_label="Note"),
        Button("Save comment"),
        method="post", action=url, cls="comment",
        hx_post=url, hx_target="#log", hx_swap="beforeend")
    return Details(Summary("Comment"), form, cls="comment-box")


def map_panel(session: GameSession, services: WebServices, campaign_id: int | None):
    """The book's player map where the party has been, with the node map folded
    under it; only the node map when the adventure has no player map."""
    node = Div(map_svg(session.state, session.adventure), cls="map")
    found = services.player_map(session.adventure.id) if campaign_id is not None else None
    within = {loc.id: loc.within for loc in session.adventure.locations if loc.within}
    seen = revealed_map(session.state, found.map, within) if found else None
    if seen is None:
        return node
    parts = [Div(player_map_svg(seen, f"/map-image/{campaign_id}", found.size),
                 cls="map book-map")]
    if not seen.here:
        parts.append(P("You are off the map.", cls="muted"))
    return Div(*parts, Details(Summary("Schematic map"), node))


def turn_entry(record: TurnRecord, earned: list[str]):
    """A turn, and the texts it earned word for word, as a room's description is."""
    return Div(P(record.player_input, cls="you"), P(record.narration, cls="dm"),
               *[P(text.strip(), cls="dm earned") for text in earned], cls="entry")


def info(line: str, body):
    return Div(P(line, cls="you"), body, cls="entry info")


def outcome_text(outcome: str) -> str:
    return {"won": "You won this adventure.", "lost": "You have fallen. The adventure is lost."
            }.get(outcome, outcome)


def status_line(scene: SceneContext, oob: bool = False):
    """Where the party is and how it is doing. The place itself is in the story."""
    party = ", ".join(f"{m.name} {m.hp}/{m.max_hp} HP" for m in scene.party)
    return Div(Span(scene.location_name, cls="room-name"), Span(f" · {party}", cls="muted"),
               id="room", **({"hx_swap_oob": "true"} if oob else {}))


def play_controls(campaign_id: int, session: GameSession, actor_id: str, oob: bool = False):
    extra = {"hx_swap_oob": "true"} if oob else {}
    if session.state.outcome != "playing":
        return Div(P(outcome_text(session.state.outcome), cls="outcome"),
                   A("Back to campaigns", href="/campaigns"),
                   comment_box(campaign_id, session), id="controls", **extra)
    scene = session.scene()
    target = {"hx_post": f"/play/{campaign_id}", "hx_target": "#log", "hx_swap": "beforeend"}
    actions = quick_actions(scene) | {line: line for line in BUILT_IN}
    buttons = [Button(label, type="button", hx_vals=_vals(line), cls="quick", **target)
               for line, label in actions.items()]
    form = Form(
        Input(name="line", placeholder="What do you do?", autocomplete="off",
              aria_label="What do you do?"),
        Button("Do it"),
        method="post", action=f"/play/{campaign_id}", cls="row",
        **target, **{"hx-on::after-request": "if (event.detail.successful) this.reset()"},
    )
    return Div(*combat_bar(scene, actor_id), Div(*buttons, cls="quick-row"), form,
               comment_box(campaign_id, session), id="controls", cls="controls",
               hx_disabled_elt="#controls button, #controls input, #controls select", **extra)


def combat_bar(scene: SceneContext, actor_id: str) -> list:
    """In a fight, the party's hit points stay in sight above the input
    (Jelle's phone play test, 2026-11-14)."""
    if not scene.in_combat:
        return []
    parts = [Span(f"{m.name} {m.hp}/{m.max_hp} HP",
                  cls="hp low" if m.hp * 3 <= m.max_hp else "hp")
             for m in scene.party]
    if scene.active_combatant == actor_id:
        parts.append(Span("Your turn", cls="turn"))
    return [Div(*parts, cls="combat-bar")]


def _vals(line: str) -> str:
    return json.dumps({"line": line})


def inventory_view(scene: SceneContext):
    blocks = []
    for m in scene.party:
        rows = [Li(f"Wears: {m.armor} (AC {m.armor_class})" if m.armor
                   else f"AC {m.armor_class}, no armour")]
        rows += [Li(f"{'Wields' if w.wielded else 'Carries'}: {w.name} ({w.stats})")
                 for w in sorted(m.weapons, key=lambda w: not w.wielded)]
        pack = [Li(i.name, P(i.description, cls="muted") if i.description else "")
                for i in m.inventory]
        blocks.append(Div(H2(m.name), Ul(*rows), P("Pack:"),
                          Ul(*pack) if pack else P("empty", cls="muted")))
    return Div(*blocks)


def character_sheet(c):
    abilities = Table(
        Tr(*[Th(a) for a in ("STR", "DEX", "CON", "INT", "WIS", "CHA")]),
        Tr(*[Td(f"{getattr(c.abilities, a)} ({_signed(c.abilities.modifier(a))})")
             for a in ("STR", "DEX", "CON", "INT", "WIS", "CHA")]),
        cls="abilities")
    in_hand = c.weapon_in_hand()
    weapons = [Li(f"{w.name}: {w.stats()} ({w.ability})" + (", in hand" if w == in_hand else ""))
               for w in c.weapons]
    skills = ", ".join(s.replace("_", " ") for s in c.skill_proficiencies) or "none"
    return Div(
        H1(c.name), P(f"Level {c.level}", cls="muted"),
        Ul(Li(f"Hit points: {c.hp} / {c.max_hp}"),
           Li(f"Armour class: {c.armor_class}" + (f" ({c.armor})" if c.armor else "")),
           Li(f"Proficiency bonus: {_signed(c.proficiency_bonus)}"),
           Li(f"Skills: {skills}"),
           *([Li("Conditions: " + ", ".join(c.conditions))] if c.conditions else [])),
        abilities, H2("Weapons"), Ul(*weapons) if weapons else P("none", cls="muted"),
    )


def _signed(n: int) -> str:
    return f"+{n}" if n >= 0 else str(n)


def campaign_nav(campaign_id: int, here: str):
    links = [("play", "Play", f"/play/{campaign_id}"),
             ("character", "Character", f"/character/{campaign_id}"),
             ("inventory", "Inventory", f"/inventory/{campaign_id}"),
             ("map", "Map", f"/map/{campaign_id}")]
    return Nav(*[A(label, href=href, cls="here" if key == here else "")
                 for key, label, href in links], cls="tabs")


def page(title: str, *content):
    menu = Nav(A("Home", href="/"), A("Campaigns", href="/campaigns"), A("Cost", href="/cost"),
               cls="top")
    return Title(f"{title} · solo-dm"), Main(menu, *content)


def not_found(campaign_id: int):
    body = page("No such campaign", H1("No such campaign"),
                P(f"There is no campaign {campaign_id}."), A("Campaigns", href="/campaigns"))
    return FtResponse(body, status_code=404)
