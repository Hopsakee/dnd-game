"""A book for a party, its fights cut down to one level-1 hero (BUILD_PLAN 8.5).
`assemble` does this to any book not written for one hero. Each encounter keeps the
difficulty the book gave it (low, moderate, high) and gets one hero's XP budget for
it: first fewer creatures, then weaker ones. The same book always gives the same
result, and the stage files stay as the book is."""

import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import yaml

from adventure_ingest.stages import Party
from adventure_ingest.stat_blocks import find_stat_block, load_stat_block
from solo_dm.core.adventure.schema import Adventure, EntityPlacement
from solo_dm.core.state.models import AttackProfile, CreatureStatBlock

HERO_LEVEL = 1


@dataclass(frozen=True)
class Tables:
    """SRD 5.2.1, srd/encounters.yaml."""

    budget: dict[int, dict[str, int]]
    xp: dict[str, int]

    @classmethod
    def load(cls, srd: Path) -> "Tables":
        data = yaml.safe_load((srd / "encounters.yaml").read_text())
        return cls(data["budget_per_character"], data["xp_by_challenge_rating"])

    def difficulty(self, xp: int, heroes: int, level: int) -> str:
        """The lowest difficulty whose budget holds it; beyond high is high."""
        return next((name for name, each in self.budget[level].items() if xp <= each * heroes),
                    "high")


Cost = Callable[[Iterable[EntityPlacement]], int]


@dataclass(frozen=True)
class Scaled:
    adventure: dict
    stat_blocks: tuple[CreatureStatBlock, ...]  # the weaker ones, new
    report: str


def unrated(creatures: Iterable[EntityPlacement], folder: Path, srd: Path) -> list[str]:
    """Why some creature cannot be weighed."""
    xp, problems = Tables.load(srd).xp, []
    for ref in sorted({c.srd_ref for c in creatures if c.attitude != "friendly"}):
        if find_stat_block(ref, folder, srd) is None:
            problems.append(f"no stat block '{ref}' in the SRD or creatures/")
        elif load_stat_block(ref, folder, srd).challenge_rating not in xp:
            problems.append(f"stat block '{ref}' has no challenge_rating up to 10")
    return problems


def scale(data: dict, party: Party, folder: Path, srd: Path) -> Scaled:
    """An encounter is everyone in one place but friends."""
    adventure = Adventure.model_validate(data)
    tables = Tables.load(srd)
    fighters = [e for e in adventure.entities if e.attitude != "friendly"]
    blocks = {e.id: load_stat_block(e.srd_ref, folder, srd) for e in fighters}

    def cost(creatures: Iterable[EntityPlacement]) -> int:
        return sum(tables.xp[blocks[e.id].challenge_rating] for e in creatures)

    def who(creatures: Iterable[EntityPlacement]) -> str:
        return ", ".join(blocks[e.id].stat_block_id for e in creatures)

    gone: set[str] = set()
    weaker: dict[str, CreatureStatBlock] = {}  # by creature
    report = ["# Scaled to one level-1 hero", "",
              f"Written for {party.heroes} heroes of level {party.level}.", "",
              "| place | difficulty | budget | the book | XP | here | XP |",
              "|---|---|---|---|---|---|---|"]
    for place in dict.fromkeys(e.location for e in fighters):
        here = [e for e in fighters if e.location == place]
        book = f"{who(here)} | {cost(here)}"
        difficulty = tables.difficulty(cost(here), party.heroes, party.level)
        budget = tables.budget[HERO_LEVEL][difficulty]
        kept = fewer(here, budget, cost, adventure, gone)
        gone |= {e.id for e in here} - {e.id for e in kept}
        if (left := cost(kept)) > budget:
            weaker |= {e.id: weaken(blocks[e.id], budget / left, place, tables) for e in kept}
            blocks |= weaker
        report.append(f"| {place} | {difficulty} | {budget} | {book} | {who(kept)} | "
                      f"{cost(kept)} |")
    refs = {creature: block.stat_block_id for creature, block in weaker.items()}
    return Scaled(without(data, gone, refs),
                  tuple({b.stat_block_id: b for b in weaker.values()}.values()),
                  "\n".join(report) + "\n")


def fewer(here: list[EntityPlacement], budget: int, cost: Cost, adventure: Adventure,
          gone: set[str]) -> list[EntityPlacement]:
    """The creatures left once enough have gone: the strongest first, then the last
    listed. Who the story needs stays: someone with a name, a challenge or an item, and
    the last one of those whose death a guard asks for. One always stays."""
    carriers = {i.carried_by for i in adventure.items}
    guards = [set(r.defeated) for _, r in adventure.requirements()]
    kept = list(here)

    def needed(e: EntityPlacement) -> bool:
        return (e.name is not None or bool(e.checks) or e.id in carriers
                or any(e.id in guard and guard <= gone | {e.id} for guard in guards))

    while cost(kept) > budget and len(kept) > 1:
        spare = [e for e in kept if not needed(e)]
        if not spare:
            break
        out = max(spare, key=lambda e: (cost([e]), kept.index(e)))
        kept.remove(out)
        gone = gone | {out.id}
    return kept


def without(data: dict, gone: set[str], refs: dict[str, str]) -> dict:
    """The adventure without the creatures that went, and the others on their new stat
    blocks. A guard that asked for the death of all asks for that of those still there."""
    entities = [{**e, "srd_ref": refs.get(e["id"], e["srd_ref"])}
                for e in data["entities"] if e["id"] not in gone]

    def clean(value):
        if isinstance(value, dict):
            return {k: ([i for i in v if i not in gone] if k == "defeated" else clean(v))
                    for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [clean(v) for v in value]
        return value

    return clean({**data, "entities": entities})


def weaken(block: CreatureStatBlock, share: float, place: str, tables: Tables
           ) -> CreatureStatBlock:
    """The same creature worth this share of its XP. What a fight costs a hero is how
    long it lasts times how hard it hits, so hit points and damage each take the
    square root of the share; how well it hits and defends stays the book's."""
    part = math.sqrt(share)
    worth = tables.xp[block.challenge_rating] * share
    rating = max((r for r in tables.xp if tables.xp[r] <= worth), key=tables.xp.get, default="0")
    return block.model_copy(update={
        "stat_block_id": f"{block.stat_block_id}_solo_{place}",
        "challenge_rating": rating,
        "scaled_from": block.stat_block_id,
        "hit_points": max(1, math.floor(block.hit_points * part)),
        "attacks": tuple(softer(a, part) for a in block.attacks)})


def softer(attack: AttackProfile, part: float) -> AttackProfile:
    """The damage dice and modifier whose average comes closest to this part of the
    book's without passing it; of equals, the most like the book's."""
    dice = re.fullmatch(r"(\d+)d(\d+)", attack.damage_dice)
    if dice is None:
        return attack
    count, sides = int(dice[1]), int(dice[2])
    target = (count * (sides + 1) / 2 + attack.damage_modifier) * part
    options = [(n * (s + 1) / 2 + m, s == sides, m, n, s)
               for n in range(1, count + 1) for s in (4, 6, 8, 10, 12) if s <= sides
               for m in range(min(0, attack.damage_modifier), max(0, attack.damage_modifier) + 1)]
    _, _, modifier, n, s = max((o for o in options if o[0] <= target), default=min(options))
    return attack.model_copy(update={
        "damage_dice": f"{n}d{s}", "damage_modifier": modifier,
        # Extra dice on top, which only some hits have: gone rather than out of proportion.
        "advantage_dice": None})
