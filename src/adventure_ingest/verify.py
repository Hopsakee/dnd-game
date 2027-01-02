"""verify, the hard gate (BUILD_PLAN M8): an adventure folder the converter is
not done with until this returns no problems."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from adventure_ingest.assemble import load_yaml
from adventure_ingest.check import schema_problems
from adventure_ingest.sorting import load_sorting, missorted
from adventure_ingest.stat_blocks import find_stat_block, shooting_problems
from solo_dm.core.adventure.map_schema import AdventureMap
from solo_dm.core.adventure.schema import (
    FORCING,
    PICKING,
    SEARCHING,
    Adventure,
    Lock,
    Requires,
)
from solo_dm.core.adventure.telling import texts_at
from solo_dm.core.state.models import AbilityScores, CreatureStatBlock


def verify(folder: Path, srd: Path) -> list[str]:
    try:
        adventure = Adventure.model_validate(
            load_yaml(folder / "adventure.yaml"))
    except ValidationError as invalid:
        return schema_problems("adventure.yaml", invalid)
    reached = explore(adventure)
    problems = [f"'{loc.id}' cannot be reached from '{adventure.start_location}'"
                for loc in adventure.locations if loc.id not in reached.locations]
    if adventure.win_condition.flag not in reached.flags:
        problems.append(f"win flag '{adventure.win_condition.flag}' cannot be set")
    problems += keys_behind_their_locks(adventure)
    problems += one_sided_locks(adventure)
    problems += missing_stat_blocks(adventure, folder, srd)
    problems += beyond_one_hero(adventure, srd)
    problems += difficulties_told(adventure)
    problems += names_given_away(adventure)
    try:
        problems += missorted(adventure, load_sorting(folder))
    except ValidationError as invalid:
        problems += schema_problems("sorting.yaml", invalid)
    if (folder / "map.yaml").is_file():
        problems += disagreements_with_the_map(adventure, load_map(folder / "map.yaml"))
    return problems


def load_map(path: Path) -> AdventureMap:
    return AdventureMap.model_validate(load_yaml(path))


def disagreements_with_the_map(adventure: Adventure, adventure_map: AdventureMap) -> list[str]:
    """Exits are the map's openings: same id, same door, leading where the
    opening's partner lies (the map convention, BUILD_PLAN M8)."""
    places = {**adventure_map.locations, **adventure_map.off_map}
    owner = {o.id: place_id for place_id, place in places.items() for o in place.openings}
    within = {loc.id: loc.within for loc in adventure.locations if loc.within}
    problems = []
    for loc in adventure.locations:
        openings = {o.id: o for o in places[loc.id].openings} if loc.id in places else {}
        # A way between a room and a place inside it (M8.5) is on no map.
        exits = {e.id: e for e in loc.exits
                 if within.get(e.to) != loc.id and within.get(loc.id) != e.to}
        problems += [f"opening '{i}' on the map is no exit of '{loc.id}'"
                     for i in openings if i not in exits]
        for exit_ in exits.values():
            opening = openings.get(exit_.id)
            if opening is None:
                problems.append(f"exit '{exit_.id}' of '{loc.id}' is no opening on the map")
                continue
            if exit_.door != (opening.kind == "door"):
                problems.append(f"exit '{exit_.id}' is a door "
                                + ("in adventure.yaml but not on the map" if exit_.door
                                   else "on the map but not in adventure.yaml"))
            if owner.get(opening.meets) != exit_.to:
                problems.append(f"exit '{exit_.id}' leads to '{exit_.to}', but on the map it "
                                f"meets '{opening.meets}' in '{owner.get(opening.meets)}'")
    return problems


# Who plays alone: the pre-made character the game starts with.
HERO = "fighter_level_1"


@dataclass(frozen=True)
class Way:
    """One way past something: the key to a lock, picking or forcing it, a
    challenge's roll, or finding what is hidden."""

    by: Literal["key", "pick", "force", "succeed", "find"]
    of: str  # exit, challenge or item id


def beyond_one_hero(adventure: Adventure, srd: Path) -> list[str]:
    """A book for a party shares its skills out; here one Fighter meets every
    obstacle (BUILD_PLAN 8.5). A roll out of his reach is a problem when nothing else
    gets him the same: a key for the lock, another way to the flag."""
    hero = load_yaml(srd / "characters" / f"{HERO}.yaml")
    abilities = AbilityScores.model_validate(hero["abilities"])

    def best(ability: str, skill: str | None) -> int:
        trained = hero["proficiency_bonus"] if skill in hero["skill_proficiencies"] else 0
        return 20 + abilities.modifier(ability) + trained

    rolls = [(Way(by, x.exit), dc, *roll) for x in adventure.locks
             for by, dc, roll in (("force", x.force_dc, FORCING), ("pick", x.pick_dc, PICKING))
             if dc is not None]
    rolls += [(Way("succeed", c.id), min(c.dc, c.retry_dc or c.dc), c.ability, c.skill)
              for c in adventure.challenges() if c.ability and c.dc]
    rolls += [(Way("find", thing.id), thing.hidden.dc, *SEARCHING)
              for thing in (*adventure.items, *(e for loc in adventure.locations
                                                for e in loc.exits)) if thing.hidden]
    too_hard = {way: (dc, best(ability, skill)) for way, dc, ability, skill in rolls
                if dc > best(ability, skill)}
    alone = explore(adventure, frozenset(too_hard))
    return [f"'{way.of}' needs DC {dc} to {way.by}; the {hero['name']} alone rolls "
            f"{most} at most, and there is no other way"
            for way, (dc, most) in too_hard.items()
            if explore(adventure, frozenset(too_hard) - {way}) != alone]


A_DIFFICULTY = re.compile(r"\bDC\b|\bdifficulty class\b", re.IGNORECASE)


def difficulties_told(adventure: Adventure) -> list[str]:
    """A DC only steers the game (BUILD_PLAN 8.3): no text the player reads, or
    the narrator tells from, holds one. Every text counts but a goal, which only
    the interpreter sees, so a new field of the schema is covered too."""
    def texts(value, owner: str):
        if isinstance(value, str):
            yield owner, value
        elif isinstance(value, dict):
            owner = value.get("id", owner)
            for name, inner in value.items():
                if name != "goal":
                    yield from texts(inner, owner)
        elif isinstance(value, list):
            for inner in value:
                yield from texts(inner, owner)

    found = [(owner, A_DIFFICULTY.search(text))
             for owner, text in texts(adventure.model_dump(mode="json"), adventure.id)]
    return [f"'{owner}' tells the player a difficulty: '{match[0]}'"
            for owner, match in found if match]


def names_given_away(adventure: Adventure) -> list[str]:
    """A stranger's name is in nothing the player or the models get before it is told:
    not in its id, and not in a text that is read aloud where it is."""
    problems = []
    for entity in adventure.entities:
        if not entity.seen_as:
            continue
        def plain(text: str) -> str:
            return re.sub(r"[^a-z0-9]+", " ", text.lower())
        name = plain(entity.name)
        if name in plain(entity.id):
            problems.append(f"the id '{entity.id}' holds the name of a stranger")
        problems += [f"the {t.part} of '{t.source}' holds the name of the stranger '{entity.id}'"
                     for t in texts_at(adventure, entity.location)
                     if t.kind == "read_aloud" and name in plain(t.text)]
    return problems


def missing_stat_blocks(adventure: Adventure, folder: Path, srd: Path) -> list[str]:
    """Every creature's srd_ref is a stat block in the SRD or the adventure's own
    creatures/ folder, as the game loads them."""
    problems = []
    for entity in adventure.entities:
        path = find_stat_block(entity.srd_ref, folder, srd)
        if path is None:
            problems.append(f"'{entity.id}' has no stat block '{entity.srd_ref}'")
            continue
        try:
            block = CreatureStatBlock.model_validate(load_yaml(path))
        except ValidationError as invalid:
            problems.append(f"{path.name}: {invalid.errors()[0]['msg']}")
            continue
        problems += shooting_problems(entity, block)
    return problems


def one_sided_locks(adventure: Adventure) -> list[str]:
    """A door is two exits; the engine opens both at once, so both carry the
    same lock (BUILD_PLAN M8, the map convention)."""
    problems, seen = [], set()
    for lock in adventure.locks:
        other = adventure.other_side(lock.exit)
        if other is None or lock.exit in seen:
            continue
        seen |= {lock.exit, other}
        other_lock = adventure.lock(other)
        if other_lock is None:
            problems.append(f"'{lock.exit}' is locked but its other side '{other}' is not")
        elif other_lock.model_dump(exclude={"exit"}) != lock.model_dump(exclude={"exit"}):
            problems.append(f"the two sides of '{lock.exit}' and '{other}' are locked differently")
    return problems


def keys_behind_their_locks(adventure: Adventure) -> list[str]:
    problems = []
    for key in sorted({lock.key for lock in adventure.locks if lock.key is not None}):
        barred = frozenset(Way("key", lock.exit) for lock in adventure.locks if lock.key == key)
        if key not in explore(adventure, barred).items:
            problems.append(f"key '{key}' lies behind a lock it opens")
    return problems


@dataclass
class Reached:
    """What a hero can get to from the start: places, items and flags, and the
    exits that open."""

    locations: set[str] = field(default_factory=set)
    items: set[str] = field(default_factory=set)
    flags: set[str] = field(default_factory=set)
    exits: set[str] = field(default_factory=set)


def explore(adventure: Adventure, closed: frozenset[Way] = frozenset()) -> Reached:
    """Walk from the start until nothing new opens: a lock opens with its key,
    by picking or forcing it, or once its flag is set. The ways in `closed` are
    not taken. A guard (M8.5) holds once its flags are
    reached and its creatures can be fought; flags it needs unset are the
    player's choice, so they are taken as holdable."""
    reached = Reached(locations={adventure.start_location})

    def can(requires: Requires, killable: set[str]) -> bool:
        return (set(requires.flags) <= reached.flags
                and set(requires.defeated) <= killable)

    while True:
        before = (len(reached.locations), len(reached.items), len(reached.flags))
        here = reached.locations
        killable = {e.id for e in adventure.entities if e.location in here}
        carriers = killable | {"party"}
        for item in adventure.items:
            if (item.location in here or item.carried_by in carriers) and can(
                    item.requires, killable) and Way("find", item.id) not in closed:
                reached.items.add(item.id)
                if item.on_take:
                    reached.flags.add(item.on_take.set_flag)
        checks = [c for loc in adventure.locations if loc.id in here for c in loc.checks]
        checks += [c for e in adventure.entities if e.location in here for c in e.checks]
        for c in checks:
            if can(c.requires, killable) and Way("succeed", c.id) not in closed:
                reached.flags.add(c.on_success.set_flag)
                if c.on_success.move_to is not None:
                    reached.locations.add(c.on_success.move_to)
        for loc in [loc for loc in adventure.locations if loc.id in here]:
            reached.flags |= {u.set_flag for u in loc.uses if can(u.requires, killable)
                              and (u.item is None or u.item in reached.items)}
            reached.flags |= {e.set_flag for e in loc.on_enter if can(e.requires, killable)}
            open_ = [e for e in loc.exits if Way("find", e.id) not in closed
                     and opens(adventure.lock(e.id), reached, closed)]
            reached.exits |= {e.id for e in open_}
            reached.locations |= {e.to for e in open_}
        if before == (len(reached.locations), len(reached.items), len(reached.flags)):
            return reached


def opens(lock: Lock | None, reached: Reached, closed: frozenset[Way]) -> bool:
    if lock is None or not lock.locked:
        return True
    ways = {"key": lock.key in reached.items, "pick": lock.pick_dc is not None,
            "force": lock.force_dc is not None}
    return (any(there and Way(by, lock.exit) not in closed for by, there in ways.items())
            or lock.opens_on_flag in reached.flags)
