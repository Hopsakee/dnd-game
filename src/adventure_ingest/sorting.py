"""Did the conversion sort the book into read aloud, earned and never told
(BUILD_PLAN 8.3)? The gold's sorting.yaml lists facts of the book with their kind
and the words that give each one away; this looks where those words ended up."""

import re
from pathlib import Path
from typing import Literal

from adventure_ingest.assemble import load_yaml
from solo_dm.core.adventure.schema import Adventure, AdventureModel

Kind = Literal["read_aloud", "earned", "never_told"]


class BookFact(AdventureModel):
    fact: str
    kind: Kind
    at: str  # the place where it is told
    words: str  # a regular expression, any case, that only a text telling it matches


class Sorting(AdventureModel):
    facts: tuple[BookFact, ...]


def load_sorting(gold: Path) -> tuple[BookFact, ...]:
    path = gold / "sorting.yaml"
    if not path.is_file():
        return ()
    return Sorting.model_validate(load_yaml(path)).facts


def texts_by_kind(adventure: Adventure, place: str) -> dict[Kind, list[str]]:
    """Every text of a place the player can come to read: at once, or earned.
    What is in neither is not told."""
    texts: dict[Kind, list[str]] = {"read_aloud": [], "earned": []}
    here = {e.id for e in adventure.entities if e.location == place}
    for loc in adventure.locations:
        if loc.id == place:
            texts["read_aloud"] += [loc.name, loc.description, loc.senses or ""]
            texts["earned"] += [c.on_success.reveals or "" for c in loc.checks]
            texts["earned"] += [h.name for h in loc.hazards]
    for creature in adventure.entities:
        if creature.id in here:
            texts["read_aloud"] += [creature.name or "", creature.activity or ""]
            texts["earned"] += [c.on_success.reveals or "" for c in creature.checks]
    for item in adventure.items:
        if item.location == place or item.carried_by in here:
            later = item.hidden or item.carried_by or not item.requires.holds((), ())
            texts["earned" if later else "read_aloud"] += [item.name, item.description]
    return texts


def where_told(adventure: Adventure, fact: BookFact) -> Kind:
    """The worst place counts: told at once beats earned."""
    texts = texts_by_kind(adventure, fact.at)
    for kind in ("read_aloud", "earned"):
        if any(re.search(fact.words, text, re.IGNORECASE) for text in texts[kind]):
            return kind
    return "never_told"
