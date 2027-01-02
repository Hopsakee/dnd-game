"""Did the conversion sort the book into read aloud, earned and never told
(BUILD_PLAN 8.3)? The gold's sorting.yaml lists facts of the book with their kind
and the words that give each one away; this looks where those words ended up."""

import re
from pathlib import Path

from pydantic import field_validator

from adventure_ingest.assemble import load_yaml
from solo_dm.core.adventure.schema import Adventure, AdventureModel
from solo_dm.core.adventure.telling import Kind, texts_at


class BookFact(AdventureModel):
    fact: str
    kind: Kind
    at: str  # the place where it is told
    words: str  # a regular expression, any case, that only a text telling it matches

    @field_validator("words")
    @classmethod
    def _is_an_expression(cls, words: str) -> str:
        try:
            re.compile(words)
        except re.error as bad:
            raise ValueError(f"no regular expression: {bad.msg}") from bad
        return words


class Sorting(AdventureModel):
    facts: tuple[BookFact, ...]


def load_sorting(gold: Path) -> tuple[BookFact, ...]:
    path = gold / "sorting.yaml"
    if not path.is_file():
        return ()
    return Sorting.model_validate(load_yaml(path)).facts


def where_told(adventure: Adventure, fact: BookFact) -> Kind:
    """The worst place counts: told at once beats earned."""
    told = {t.kind for t in texts_at(adventure, fact.at)
            if re.search(fact.words, t.text, re.IGNORECASE)}
    return next((kind for kind in ("read_aloud", "earned") if kind in told), "never_told")


def missorted(adventure: Adventure, facts: tuple[BookFact, ...]) -> list[str]:
    """What the folder's own sorting.yaml says and the adventure does not follow.
    Names the fact by its number: the words are the book's."""
    places = {loc.id for loc in adventure.locations}
    problems = []
    for n, fact in enumerate(facts, 1):
        if fact.at not in places:
            problems.append(f"sorting.yaml: fact {n} is at '{fact.at}', which is no place")
        elif (told := where_told(adventure, fact)) != fact.kind:
            problems.append(f"sorting.yaml: fact {n} at '{fact.at}' is {told}, "
                            f"and should be {fact.kind}")
    return problems
