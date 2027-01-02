"""Entry point: wires adapters into core services and runs a command."""

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path

import yaml
from rich.console import Console

from solo_dm.core.adventure.initial_state import initial_state
from solo_dm.core.adventure.schema import Adventure
from solo_dm.core.ports import CampaignStorePort, DicePort, LLMPort
from solo_dm.core.state.models import GameState
from solo_dm.core.turn.session import GameSession
from solo_dm.infrastructure.adventures.yaml_adventure_source import (
    UnknownAdventure,
    YamlAdventureSource,
)
from solo_dm.infrastructure.dice.random_dice import RandomDice
from solo_dm.infrastructure.dice.seeded_dice import SeededDice
from solo_dm.infrastructure.llm.anthropic_llm import AnthropicLLM, make_anthropic_client
from solo_dm.infrastructure.llm.cost_log import CostLog
from solo_dm.infrastructure.llm.fake_llm import FakeLLM
from solo_dm.infrastructure.lore.fts_lore_index import FtsLoreIndex
from solo_dm.infrastructure.persistence.sqlite_campaign_store import (
    SQLiteCampaignStore,
    UnknownCampaign,
)
from solo_dm.infrastructure.settings import anthropic_connection, load_settings
from solo_dm.infrastructure.srd.yaml_srd_catalog import YamlSrdCatalog
from solo_dm.infrastructure.terminal.terminal_game import TerminalGame
from solo_dm.infrastructure.web.app import WebServices, create_web_app

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOLO_ACTOR = "hero"
CAMPAIGN_FILE = "campaigns.db"


def build_session(
    adventure_id: str,
    dice: DicePort,
    llm: LLMPort,
    root: Path = PROJECT_ROOT,
    store: CampaignStorePort | None = None,
    campaign_id: int | None = None,
) -> GameSession:
    """A new game of adventure_id, stored as a new campaign when a store is given;
    or, with campaign_id, that campaign resumed from the store. The terminal and
    the web app both start their games here."""
    settings = load_settings(root)
    lore = FtsLoreIndex(settings.paths.lore)
    if store is not None and campaign_id is not None:
        return GameSession.resume(store, campaign_id, llm, dice, lore)
    adventure, state = opening(adventure_source(settings), YamlSrdCatalog(settings.paths.srd),
                               adventure_id)
    if store is None:
        return GameSession(adventure, state, llm, dice, lore=lore)
    return GameSession.start_campaign(store, adventure, state, llm, dice, lore)


def opening(source: YamlAdventureSource, catalog: YamlSrdCatalog, adventure_id: str
            ) -> tuple[Adventure, GameState]:
    """The adventure and the state it starts in, with the premade Fighter."""
    adventure = source.load(adventure_id)
    hero = catalog.premade_character("fighter_level_1", character_id=SOLO_ACTOR, player_id="jelle")
    own = source.stat_blocks(adventure_id)  # the book's own monsters before the SRD's
    bestiary = {e.srd_ref: own.get(e.srd_ref) or catalog.stat_block(e.srd_ref)
                for e in adventure.entities}
    return adventure, initial_state(adventure, [hero], bestiary)


def adventure_source(settings) -> YamlAdventureSource:
    return YamlAdventureSource(settings.paths.adventures, *settings.paths.extra_adventures)


def build_terminal_game(
    adventure_id: str,
    dice: DicePort,
    llm: LLMPort,
    console: Console,
    root: Path = PROJECT_ROOT,
    spend: Callable[[], float] | None = None,
    store: CampaignStorePort | None = None,
    campaign_id: int | None = None,
) -> TerminalGame:
    session = build_session(adventure_id, dice, llm, root, store, campaign_id)
    return TerminalGame(session, SOLO_ACTOR, console, spend)


def build_web_app(
    root: Path = PROJECT_ROOT,
    campaigns: Path | None = None,
    llm: Callable[[int | None], LLMPort] | None = None,
    seed: int | None = None,
):
    """The web app over the campaign store at `campaigns` (default: the one the
    terminal uses). llm gives the model for a campaign id (None: a new one); without
    it the model is the one settings.yaml names. seed fixes the dice."""
    llm = llm or _web_llm(root)
    settings = load_settings(root)
    path = campaigns or settings.paths.campaigns / CAMPAIGN_FILE

    def dice() -> DicePort:
        return SeededDice(seed) if seed is not None else RandomDice()

    def open_session(campaign_id: int) -> GameSession:
        store = SQLiteCampaignStore(path)  # one per request: sqlite3 connections stay
        store.load(campaign_id)            # in their thread; unknown ids fail here
        return build_session("", dice(), llm(campaign_id), root, store, campaign_id)

    def new_session(adventure_id: str) -> GameSession:
        model = llm(None)
        session = build_session(adventure_id, dice(), model, root, SQLiteCampaignStore(path))
        if isinstance(model, AnthropicLLM):
            model.campaign = f"campaign {session.campaign_id}"
        return session

    return create_web_app(WebServices(
        open_session=open_session,
        new_session=new_session,
        list_campaigns=lambda: SQLiteCampaignStore(path).list_campaigns(),
        remove_campaign=lambda campaign_id: SQLiteCampaignStore(path).remove(campaign_id),
        adventures=lambda: adventure_source(settings).available(),
        cost_report=lambda: CostLog(settings.paths.llm_call_log).report(),
        actor_id=SOLO_ACTOR,
        static=root / "static",
        player_map=lambda adventure_id: _player_map(settings, adventure_id),
    ))


def _player_map(settings, adventure_id: str):
    try:
        return adventure_source(settings).player_map(adventure_id)
    except UnknownAdventure:  # a campaign of an adventure since removed
        return None


def main(argv: list[str] | None = None, root: Path = PROJECT_ROOT) -> int:
    parser = argparse.ArgumentParser(prog="solo-dm", description="Solo D&D 5e engine.")
    commands = parser.add_subparsers(dest="command", required=True)
    play = commands.add_parser("play", help="play an adventure in the terminal")
    play.add_argument("--adventure", default="core_five_rooms")
    play.add_argument("--campaign", type=int, help="resume this campaign instead of a new one")
    play.add_argument("--seed", type=int, help="seed the dice for a reproducible game")
    play.add_argument("--fake", action="store_true",
                      help="play with the keyword fake model: no network, no cost")
    commands.add_parser("campaigns", help="list the stored campaigns")
    rewind = commands.add_parser("rewind", help="return a campaign to an earlier turn")
    rewind.add_argument("campaign", type=int)
    rewind.add_argument("turn", type=int, help="the last turn to keep (0: the start)")
    turns = commands.add_parser("turns", help="list a campaign's turns, superseded ones too")
    turns.add_argument("campaign", type=int)
    turns.add_argument("--fallback", action="store_true", help="only ability-check fallbacks")
    turns.add_argument("--rejected", action="store_true", help="only rejected intents")
    comments = commands.add_parser(
        "comments", help="your spoiler-free comments, as YAML for the converter")
    comments.add_argument("--adventure", help="only those on this adventure")
    commands.add_parser("cost", help="print model spend per day and per campaign")
    web = commands.add_parser("web", help="serve the web app (FastHTML + htmx)")
    web.add_argument("--host", default="127.0.0.1",
                     help="address to listen on (default: this machine only)")
    web.add_argument("--port", type=int, default=5001)
    args = parser.parse_args(argv)
    if args.command == "cost":
        settings = load_settings(root)
        print(CostLog(settings.paths.llm_call_log).report())
        return 0
    if args.command == "web":
        import uvicorn

        uvicorn.run(build_web_app(root), host=args.host, port=args.port)
        return 0
    try:
        return {"play": _play, "campaigns": _campaigns, "rewind": _rewind,
                "turns": _turns, "comments": _comments}[args.command](args, root)
    except (UnknownAdventure, UnknownCampaign) as unknown:
        print(unknown, file=sys.stderr)
        return 2


def campaign_store(root: Path) -> SQLiteCampaignStore:
    return SQLiteCampaignStore(load_settings(root).paths.campaigns / CAMPAIGN_FILE)


def _play(args, root: Path) -> int:
    dice = SeededDice(args.seed) if args.seed is not None else RandomDice()
    console = Console()
    store = campaign_store(root)
    if args.campaign is not None:
        store.load(args.campaign)  # an unknown id fails here, before any model is set up
    llm, spend = _choose_llm(args, root, console)
    game = build_terminal_game(args.adventure, dice, llm, console, root, spend,
                               store=store, campaign_id=args.campaign)
    campaign_id = game.session.campaign_id
    if isinstance(llm, AnthropicLLM):
        llm.campaign = f"campaign {campaign_id}"
    if args.campaign is None:
        console.print(f"[dim]Campaign {campaign_id}: saved after every turn.[/dim]")
    else:
        console.print(f"[dim]Resuming campaign {campaign_id} "
                      f"after turn {len(game.session.turns)}.[/dim]")
    outcome = game.run(lambda: input("> "))
    console.print(f"[bold]Outcome: {outcome}[/bold]")
    if outcome == "playing":
        console.print(f"Resume with: uv run solo-dm play --campaign {campaign_id}")
    return 0


def _campaigns(args, root: Path) -> int:
    campaigns = campaign_store(root).list_campaigns()
    if not campaigns:
        print("No campaigns yet. Start one with: uv run solo-dm play")
    for c in campaigns:
        print(f"{c.campaign_id:>3}  {c.created_at}  {c.title} ({c.adventure_id}), "
              f"{c.turns} turns, {c.outcome}")
    return 0


def _rewind(args, root: Path) -> int:
    campaign_store(root).rewind(args.campaign, args.turn)
    print(f"Campaign {args.campaign} is back after turn {args.turn}; later turns are kept "
          f"as superseded. Resume with: uv run solo-dm play --campaign {args.campaign}")
    return 0


def _turns(args, root: Path) -> int:
    log = campaign_store(root).turn_log(args.campaign, args.fallback, args.rejected)
    for t in log:
        marks = [m for m, on in (("superseded", t.superseded), ("fallback", t.fallback),
                                 ("rejected", t.validation_error is not None),
                                 (f"flag: {t.flag_note}", t.flag_note)) if on]
        action = t.intent.action if t.intent else "-"
        print(f"{t.turn_number:>3}  {t.player_input!r} -> {action}"
              + (f"  [{'; '.join(marks)}]" if marks else ""))
    if not log:
        print("No turns.")
    return 0


def _comments(args, root: Path) -> int:
    found = campaign_store(root).comments(args.adventure)
    # Plain data, quoted as YAML needs it; the converter's agent reads it.
    print(yaml.safe_dump({"comments": found}, sort_keys=False, allow_unicode=True, width=90),
          end="")
    return 0


def _choose_llm(args, root: Path, console: Console) -> tuple[LLMPort, Callable[[], float] | None]:
    settings = load_settings(root)
    if args.fake or settings.llm.provider == "fake":
        console.print(
            "[dim](fake model: try 'go north', 'attack goblin', 'search', 'take key')[/dim]"
        )
        return FakeLLM(), None
    connection = anthropic_connection(settings, os.environ)
    log = CostLog(settings.paths.llm_call_log, settings.cost.daily_cap_usd)
    # The campaign label is set once the campaign exists (see _play).
    llm = AnthropicLLM(make_anthropic_client(connection), settings.llm, log, campaign="")
    console.print(f"[dim](model: {settings.llm.model_for('narrator')}; "
                  "type 'cost' for this session's spend)[/dim]")
    return llm, lambda: llm.spent_usd


def _web_llm(root: Path) -> Callable[[int | None], LLMPort]:
    settings = load_settings(root)
    if settings.llm.provider == "fake":
        return lambda campaign_id: FakeLLM()
    connection = anthropic_connection(settings, os.environ)

    def llm(campaign_id: int | None) -> LLMPort:
        log = CostLog(settings.paths.llm_call_log, settings.cost.daily_cap_usd)
        label = f"campaign {campaign_id}" if campaign_id is not None else ""
        return AnthropicLLM(make_anthropic_client(connection), settings.llm, log, campaign=label)

    return llm
