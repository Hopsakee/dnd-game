"""Every text of an adventure a player can come to read, and how: read aloud on
arrival, or earned (BUILD_PLAN 8.3). The converter's checks and the comments made
while playing both read the adventure through this, so they mean the same."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from solo_dm.core.adventure.schema import Adventure, CheckConsequence

Kind = Literal["read_aloud", "earned", "never_told"]
ToldAs = Kind | Literal["narrated"]  # narrated: the model's words, not the adventure's


@dataclass(frozen=True)
class AdventureText:
    kind: Kind
    at: str  # the place where it is told
    source: str  # the id of the place, creature, item, hazard or challenge it is from
    part: Literal["name", "description", "senses", "activity", "reveals"]
    text: str


def texts_at(adventure: Adventure, place: str) -> Iterator[AdventureText]:
    loc = next((loc for loc in adventure.locations if loc.id == place), None)
    if loc is None:
        return  # a conversion may lack a place the gold has
    here = [e for e in adventure.entities if e.location == place]
    yield AdventureText("read_aloud", place, loc.id, "name", loc.name)
    yield AdventureText("read_aloud", place, loc.id, "description", loc.description)
    if loc.senses:
        yield AdventureText("read_aloud", place, loc.id, "senses", loc.senses)
    yield from _earned(place, loc.checks)
    for hazard in loc.hazards:
        yield AdventureText("earned", place, hazard.id, "name", hazard.name)
    for creature in here:
        if creature.name:
            yield AdventureText("read_aloud", place, creature.id, "name", creature.name)
        if creature.activity:
            yield AdventureText("read_aloud", place, creature.id, "activity", creature.activity)
        yield from _earned(place, creature.checks)
    for item in adventure.items:
        carried = item.carried_by in {e.id for e in here}
        if item.location == place or carried:
            later = item.hidden or carried or not item.requires.holds((), ())
            kind = "earned" if later else "read_aloud"
            yield AdventureText(kind, place, item.id, "name", item.name)
            if item.description:
                yield AdventureText(kind, place, item.id, "description", item.description)


def _earned(place: str, checks: tuple[CheckConsequence, ...]) -> Iterator[AdventureText]:
    for check in checks:
        if check.on_success.reveals:
            yield AdventureText("earned", place, check.id, "reveals", check.on_success.reveals)
