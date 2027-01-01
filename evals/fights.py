"""How often does the level-1 Fighter win each fight of an adventure (BUILD_PLAN
8.5)? An XP budget is an estimate; this plays every encounter out with the game's
own rules, at full hit points, without a potion or a guardian, swinging at whoever
still stands. Runs on Pydantic Evals, a case per place, always with the same dice.

    uv run python evals/fights.py <adventure folder> [--runs 200] [--names]

Without --names the places are numbered, so the output gives no secret away."""

import argparse
from pathlib import Path

from pydantic_evals import Case, Dataset

from adventure_ingest.evaluate import run
from solo_dm.composition_root import SOLO_ACTOR, opening
from solo_dm.core.adventure.schema import Adventure
from solo_dm.core.state.apply import apply_events
from solo_dm.core.state.models import GameState
from solo_dm.core.turn.combat import should_start_combat, start_combat
from solo_dm.core.turn.intent import Intent
from solo_dm.core.turn.resolve import resolve_intent
from solo_dm.infrastructure.adventures.yaml_adventure_source import YamlAdventureSource
from solo_dm.infrastructure.dice.seeded_dice import SeededDice
from solo_dm.infrastructure.srd.yaml_srd_catalog import YamlSrdCatalog

REPO = Path(__file__).resolve().parents[1]
TOO_LONG = 100  # turns


def win_rates(folder: Path, runs: int = 200) -> dict[str, float]:
    folder = folder.resolve()
    adventure, start = opening(YamlAdventureSource(folder.parent), YamlSrdCatalog(REPO / "srd"),
                               folder.name)
    places = dict.fromkeys(e.location for e in adventure.entities if e.attitude != "friendly")

    def won(place: str) -> float:
        there = start.model_copy(update={"party_location": place, "rescues_left": 0})
        return sum(hero_wins(there, adventure, seed) for seed in range(runs)) / runs

    dataset = Dataset(name="fights", cases=[Case(name=p, inputs=p) for p in places])
    return {case.name: case.output for case in run(dataset, won)}


def hero_wins(state: GameState, adventure: Adventure, seed: int) -> bool:
    dice = SeededDice(seed)
    if should_start_combat(state):  # as on walking in
        state = apply_events(state, start_combat(state, dice))
    here = [i for i, c in state.creatures.items() if c.location == state.party_location]
    for turn in range(TOO_LONG):
        standing = [state.creatures[i] for i in here if state.creatures[i].alive]
        foes = [c for c in standing if c.attitude == "hostile"]
        if not foes and turn == 0:  # nobody attacks on sight, so the hero starts it
            foes = [c for c in standing if c.attitude == "indifferent"]
        if not foes:
            return True
        swing = Intent(action="attack", target_id=foes[0].creature_id)
        turn = resolve_intent(state, adventure, SOLO_ACTOR, swing, dice)
        state = apply_events(state, turn.events)
        if state.party[SOLO_ACTOR].defeated or state.outcome == "lost":
            return False
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--runs", type=int, default=200)
    parser.add_argument("--names", action="store_true", help="name the places (spoilers)")
    args = parser.parse_args()
    for n, (place, rate) in enumerate(win_rates(args.folder, args.runs).items(), 1):
        print(f"{place if args.names else f'fight {n}'}: won {rate:.0%}")


if __name__ == "__main__":
    main()
