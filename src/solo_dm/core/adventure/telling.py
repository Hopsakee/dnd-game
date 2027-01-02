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
    source: str  # the id of the place, creature, item, hazard or challenge it is from
    part: Literal["name", "seen_as", "description", "senses", "activity", "reveals"]
    text: str


def texts_at(adventure: Adventure, place: str) -> Iterator[AdventureText]:
    loc = next((loc for loc in adventure.locations if loc.id == place), None)
    if loc is None:
        return  # a conversion may lack a place the gold has
    here = [e for e in adventure.entities if e.location == place]
    yield AdventureText("read_aloud", loc.id, "name", loc.name)
    yield AdventureText("read_aloud", loc.id, "description", loc.description)
    if loc.senses:
        yield AdventureText("read_aloud", loc.id, "senses", loc.senses)
    yield from _earned(loc.checks)
    for hazard in loc.hazards:
        yield AdventureText("earned", hazard.id, "name", hazard.name)
    for creature in here:
        if creature.seen_as:
            yield AdventureText("read_aloud", creature.id, "seen_as", creature.seen_as)
        if creature.name:
            kind = "earned" if creature.seen_as else "read_aloud"
            yield AdventureText(kind, creature.id, "name", creature.name)
        if creature.activity:
            yield AdventureText("read_aloud", creature.id, "activity", creature.activity)
        yield from _earned(creature.checks)
    holders = {e.id for e in here}
    for item in adventure.items:
        carried = item.carried_by in holders
        if item.location == place or carried:
            later = item.hidden or carried or not item.requires.holds((), ())
            kind = "earned" if later else "read_aloud"
            yield AdventureText(kind, item.id, "name", item.name)
            if item.description:
                yield AdventureText(kind, item.id, "description", item.description)


def _earned(checks: tuple[CheckConsequence, ...]) -> Iterator[AdventureText]:
    for check in checks:
        if check.on_success.reveals:
            yield AdventureText("earned", check.id, "reveals", check.on_success.reveals)
