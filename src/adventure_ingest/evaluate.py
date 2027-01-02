"""eval: a conversion against its gold, field by field (BUILD_PLAN M8). Each
field is a set of facts; precision is the share of the conversion's facts that
are in the gold, recall the share of the gold's facts the conversion found. They
tell whether a change to a skill made conversions better or worse. With a
sorting.yaml in the gold, also fact by fact: was it read aloud, earned or never
told, as the book has it (BUILD_PLAN 8.3)?

Both run on Pydantic Evals, locally: a case per field and per fact.

Corridors are numbered in reading order, so one cut differently renumbers all that
follow. With cells in both maps a corridor is therefore compared with the gold's
corridor on the same spot, whatever their numbers."""

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import EqualsExpected, Evaluator, EvaluatorContext

from adventure_ingest.assemble import load_yaml
from adventure_ingest.sorting import BookFact, load_sorting, where_told
from solo_dm.core.adventure.map_schema import AdventureMap
from solo_dm.core.adventure.schema import Adventure, ItemPlacement, Lock
from solo_dm.core.adventure.telling import Kind
from solo_dm.core.state.models import CreatureStatBlock


@dataclass(frozen=True)
class Score:
    precision: float
    recall: float
    missing: list[str]  # in the gold, not in the conversion
    extra: list[str]  # in the conversion, not in the gold


def score(conversion: Counter, gold: Counter) -> Score:
    right = sum((conversion & gold).values())
    return Score(
        precision=right / sum(conversion.values()) if conversion else float(not gold),
        recall=right / sum(gold.values()) if gold else 1.0,
        missing=sorted((gold - conversion).elements()),
        extra=sorted((conversion - gold).elements()),
    )


@dataclass
class AgainstGold(Evaluator[str, Counter, None]):
    def evaluate(self, ctx: EvaluatorContext[str, Counter, None]) -> dict[str, float]:
        s = score(ctx.output, ctx.expected_output)
        return {"precision": s.precision, "recall": s.recall}


def evaluate(conversion: Path, gold: Path) -> dict[str, Score]:
    names = gold_names(conversion, gold)
    ours = adventure_facts(load_adventure(conversion, names), conversion)
    theirs = adventure_facts(load_adventure(gold), gold)
    if (gold / "map.yaml").is_file():
        ours |= map_facts(load_map(conversion, names))
        theirs |= map_facts(load_map(gold))
    dataset = Dataset(name="fields", evaluators=[AgainstGold()],
                      cases=[Case(name=name, inputs=name, expected_output=facts)
                             for name, facts in theirs.items()])
    return {case.name: score(case.output, case.expected_output)
            for case in run(dataset, ours.__getitem__)}


def run(dataset: Dataset, task) -> list:
    """The evaluated cases. Pydantic Evals sets a case that raised aside; here that is
    a fault in the eval, and it must not go by unseen."""
    report = dataset.evaluate_sync(task, progress=False)
    if report.failures:
        raise RuntimeError("; ".join(f"{f.name}: {f.error_message}" for f in report.failures))
    return report.cases


@dataclass(frozen=True)
class Sorted:
    fact: BookFact
    told: Kind  # where the conversion tells it
    right: bool


def evaluate_sorting(conversion: Path, gold: Path) -> list[Sorted]:
    facts = load_sorting(gold)
    if not facts:
        return []
    adventure = load_adventure(conversion, gold_names(conversion, gold))
    dataset = Dataset(name="sorting", evaluators=[EqualsExpected()],
                      cases=[Case(name=f.fact, inputs=f, expected_output=f.kind) for f in facts])
    return [Sorted(case.inputs, case.output, case.assertions["EqualsExpected"].value)
            for case in run(dataset, lambda fact: where_told(adventure, fact))]


Names = dict[str, str]  # an id of the conversion -> the gold's for the same spot


def gold_names(conversion: Path, gold: Path) -> Names:
    """Each corridor under the number of the gold's corridor it shares the most cells
    with, and so its openings and any place inside it. One that the gold does not have
    gets "extra_" before it."""
    ours, theirs = (corridors(load_map(folder)) for folder in (conversion, gold))
    if not any(ours.values()) or not any(theirs.values()):
        return {}
    shared = sorted(((len(mine & other), a, b) for a, mine in ours.items()
                     for b, other in theirs.items() if mine & other),
                    key=lambda s: (-s[0], s[1:]))
    names: Names = {}
    for _, a, b in shared:
        if a not in names and b not in names.values():
            names[a] = b
    ids = [i for loc in load_adventure(conversion).locations
           for i in (loc.id, *(e.id for e in loc.exits))]
    ids += [i for place, location in load_map(conversion).locations.items()
            for i in (place, *(o.id for o in location.openings))]
    for a in ours:
        to = names.get(a, f"extra_{a}")
        names |= {i: to + i.removeprefix(a) for i in ids if re.fullmatch(rf"{a}([a-z]|_\w+)?", i)}
    return names


def corridors(adventure_map: AdventureMap) -> dict[str, set[tuple[int, int]]]:
    return {place: location.squares() for place, location in adventure_map.locations.items()
            if re.fullmatch(r"c\d+", place)}


def renamed(data, names: Names):
    """The same data with every id in `names` under its new name."""
    if isinstance(data, dict):
        return {names.get(k, k): renamed(v, names) for k, v in data.items()}
    if isinstance(data, list):
        return [renamed(v, names) for v in data]
    return names.get(data, data) if isinstance(data, str) else data


def load_adventure(folder: Path, names: Names | None = None) -> Adventure:
    return Adventure.model_validate(renamed(load_yaml(folder / "adventure.yaml"), names or {}))


def load_map(folder: Path, names: Names | None = None) -> AdventureMap:
    """Without a map.yaml an empty one: then nothing on it was found."""
    path = folder / "map.yaml"
    if not path.is_file():
        return AdventureMap(image="", locations={})
    return AdventureMap.model_validate(renamed(load_yaml(path), names or {}))


def adventure_facts(adventure: Adventure, folder: Path) -> dict[str, Counter]:
    """The facts each field is scored on. Ids a converter chooses freely (items,
    flags, checks, creatures) are left out; places and exits follow the map
    convention, so their ids are compared."""
    where = {e.id: e.location for e in adventure.entities}
    keys = {lock.key for lock in adventure.locks}
    win = adventure.win_condition.flag

    def item(i: ItemPlacement) -> str:
        if i.coins is not None:
            what = str(i.coins)
        elif i.weapon is not None:
            what = f"a weapon ({i.weapon.damage_dice} {i.weapon.damage_type})"
        elif i.effect is not None:
            what = f"healing {i.effect.heal}"
        elif i.id in keys:
            what = "a key"
        elif i.on_take is not None and i.on_take.set_flag == win:
            what = "the goal"
        else:
            what = "an item"
        carrier = where.get(i.carried_by or "", "the party")
        place = i.location if i.location else f"a creature in {carrier}"
        hidden = f", hidden DC {i.hidden.dc}" if i.hidden else ""
        guard = (", one of a choice" if i.requires.not_flags else "") + (
            ", only after something" if i.requires.flags or i.requires.defeated else "")
        return f"{what} in {place}{hidden}{guard}"

    def lock(lock: Lock) -> list[str]:
        ways = [("a key" if lock.key else None),
                (f"pick DC {lock.pick_dc}" if lock.pick_dc else None),
                (f"force DC {lock.force_dc}" if lock.force_dc else None),
                ("a flag" if lock.opens_on_flag else None)]
        return [f"{lock.exit}: {way}" for way in ways if way]

    def check(c, at: str) -> str:
        skill = f" ({c.skill})" if c.skill else ""
        how = f"earned by {c.by}" if c.by else f"{c.ability}{skill} DC {c.dc}"
        fact = f"{how} at {at}"
        if c.on_success.reveals is not None:
            fact += ", tells something"
        if c.requires.defeated:
            fact += f", after defeating {len(c.requires.defeated)}"
        if c.retry_dc is not None:
            fact += f", retry DC {c.retry_dc}"
        if c.on_failure is not None:
            fact += f", {c.on_failure.damage_dice} {c.on_failure.damage_type} on failure"
        if c.on_success.move_to is not None:
            fact += f", moves to {c.on_success.move_to}"
        return fact

    def hazard(h, at: str) -> str:
        effects = [f"{h.damage_dice} {h.damage_type}" if h.damage_dice else None, h.condition]
        hidden = f", hidden DC {h.hidden.dc}" if h.hidden else ""
        effect = " and ".join(e for e in effects if e)
        return f"{h.save.ability} save DC {h.save.dc}, {effect} in {at}{hidden}"

    checks = [(c, loc.id) for loc in adventure.locations for c in loc.checks]
    checks += [(c, e.location) for e in adventure.entities for c in e.checks]
    goal = [f"a check at {at}" for c, at in checks if c.on_success.set_flag == win]
    goal += [f"taking an item in {i.location or where.get(i.carried_by)}"
             for i in adventure.items if i.on_take and i.on_take.set_flag == win]
    goal += [f"a use at {loc.id}" for loc in adventure.locations for u in loc.uses
             if u.set_flag == win]
    goal += [f"arriving in {loc.id}" for loc in adventure.locations for e in loc.on_enter
             if e.set_flag == win]
    blocks = [CreatureStatBlock.model_validate(load_yaml(p))
              for p in sorted((folder / "creatures").glob("*.yaml"))]
    return {
        "locations": Counter(loc.id for loc in adventure.locations),
        "links": Counter(f"{loc.id} -> {e.to}{' through a door' if e.door else ''}"
                         for loc in adventure.locations for e in loc.exits),
        "monsters": Counter(f"{e.srd_ref} in {e.location}" for e in adventure.entities),
        "items": Counter(item(i) for i in adventure.items),
        "locks": Counter(fact for x in adventure.locks for fact in lock(x)),
        "checks": Counter(check(c, at) for c, at in checks),
        "hazards": Counter(hazard(h, loc.id) for loc in adventure.locations
                           for h in loc.hazards),
        "goal": Counter(goal),
        "stat blocks": Counter(
            f"{b.name}: AC {b.armor_class}, HP {b.hit_points}, "
            + ", ".join(f"{a.name} +{a.attack_bonus} {a.damage_dice}" for a in b.attacks)
            for b in blocks if b.scaled_from is None),
    }


def map_facts(adventure_map: AdventureMap) -> dict[str, Counter]:
    places = {**adventure_map.locations, **adventure_map.off_map}
    return {
        "map places": Counter(list(places)),
        "map openings": Counter(f"{o.id} {o.kind} meets {o.meets}"
                                for place in places.values() for o in place.openings),
    }


def render(conversion: Path, gold: Path, report: dict[str, Score],
           sorting: list[Sorted]) -> str:
    """The eval report as Markdown: the table, then what was missed or added, then
    what was told in the wrong way."""
    lines = [f"# Eval: {conversion.name} against {gold}", "",
             "Precision: the share of the conversion's facts that are in the gold. "
             "Recall: the share of the gold's facts the conversion found.", "",
             "| field | precision | recall | missing | extra |", "|---|---|---|---|---|"]
    lines += [f"| {name} | {s.precision:.2f} | {s.recall:.2f} | {len(s.missing)} | {len(s.extra)} |"
              for name, s in report.items()]
    for name, s in report.items():
        if s.missing or s.extra:
            lines += ["", f"## {name}", ""]
            lines += [f"- missing: {fact}" for fact in s.missing]
            lines += [f"- extra: {fact}" for fact in s.extra]
    if sorting:
        wrong = [s for s in sorting if not s.right]
        lines += ["", "## read aloud, earned, never told", "",
                  f"{len(sorting) - len(wrong)} of {len(sorting)} facts are told as the book "
                  "has it.", ""]
        lines += [f"- {s.fact.fact} ({s.fact.at}): should be {s.fact.kind}, is {s.told}"
                  for s in wrong]
    return "\n".join(lines) + "\n"
