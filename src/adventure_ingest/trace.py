"""The record of one conversion, so the next book converts better (BUILD_PLAN 8.4).

| file             | who writes it                 | holds                                  |
|------------------|-------------------------------|----------------------------------------|
| trace.yaml       | `trace`, then the converter   | sources, models, skills commit, calls  |
| findings*.yaml   | a checker, then the converter | what a checker found, and the answer   |

Both hold book text and secrets: they stay in dnd-adventures, and the code here
prints ids and counts, never their content."""

import hashlib
import subprocess
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from adventure_ingest.assemble import dump_yaml, load_yaml
from adventure_ingest.check import schema_problems
from solo_dm.core.adventure.schema import AdventureModel
from solo_dm.core.adventure.telling import Kind, ToldAs

REPO = Path(__file__).resolve().parents[2]
PLUGIN = "plugins/adventure-converter"
Stage = Literal["map", "locations", "creatures", "items", "challenges"]


class Source(AdventureModel):
    """A file the conversion was made from; its checksum tells editions apart."""

    file: str
    sha256: str


class Call(AdventureModel):
    """A judgement the book leaves open, made by the converter itself."""

    id: str
    stage: Stage
    passage: str = Field(min_length=1, description="the page, and what the book says there")
    open: str = Field(description="what it leaves open, with the readings considered")
    choice: str
    reason: str
    rule: str | None = Field(default=None, description="a rule or example that would have "
                             "settled it: a lesson for the skill")


class PlayFlag(AdventureModel):
    """Something that felt wrong while playing, traced back to its cause."""

    date: date
    flag: str
    cause: str | None = None  # the id of the call or finding behind it, or None
    # A spoiler-free comment: how the text was told, and how it should be.
    told_as: ToldAs | None = None
    should_be: Kind | None = None


class Trace(AdventureModel):
    book_id: str
    started: date
    converter: str  # model id
    skills_commit: str
    sources: tuple[Source, ...] = Field(min_length=1)
    calls: tuple[Call, ...] = ()
    engine_gaps: tuple[str, ...] = ()
    lessons: tuple[str, ...] = ()
    play_flags: tuple[PlayFlag, ...] = ()


class Finding(AdventureModel):
    """Where a checker thinks the conversion departs from the book."""

    id: str
    stage: Stage
    kind: Literal["given_away", "withheld", "missing", "invented", "wrong"]
    passage: str = Field(min_length=1, description="the page, and what the book says there")
    problem: str = Field(description="what the adventure has instead, and where")
    answer: Literal["fixed", "rejected", "engine_gap"] | None = Field(
        default=None, description="the converter's, after looking in the book again")
    reason: str | None = None


class Findings(AdventureModel):
    checker: str  # model id
    findings: tuple[Finding, ...] = ()


def start(folder: Path, sources: list[Path], converter: str) -> list[str]:
    """Writes the facts of a new trace; the converter adds its calls."""
    path = folder / "trace.yaml"
    if path.exists():
        return ["trace.yaml is there already: a conversion has one trace"]
    trace = Trace(
        book_id=folder.resolve().name, started=date.today(), converter=converter,
        skills_commit=skills_commit(),
        sources=tuple(Source(file=s.name, sha256=hashlib.sha256(s.read_bytes()).hexdigest())
                      for s in sources))
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_yaml(trace.model_dump(mode="json")))
    return []


def skills_commit() -> str:
    """The plugin's last commit, marked when its files have changed since."""
    def git(*args: str) -> str:
        done = subprocess.run(["git", "-C", str(REPO), *args, "--", PLUGIN],
                              capture_output=True, text=True, check=False)
        return done.stdout.strip()

    commit = git("log", "-1", "--format=%h") or "unknown"
    return f"{commit}, changed" if git("status", "--porcelain") else commit


def check_trace(folder: Path) -> list[str]:
    """Is the record complete: a checker other than the converter has looked, and
    every finding has an answer?"""
    try:
        trace = Trace.model_validate(load_yaml(folder / "trace.yaml"))
    except FileNotFoundError:
        return ["trace.yaml is missing"]
    except ValidationError as invalid:
        return schema_problems("trace.yaml", invalid)
    problems, ids, checkers = [], [c.id for c in trace.calls], []
    for path in sorted(folder.glob("findings*.yaml")):
        try:
            found = Findings.model_validate(load_yaml(path))
        except ValidationError as invalid:
            problems += schema_problems(path.name, invalid)
            continue
        ids += [f.id for f in found.findings]
        checkers.append(found.checker)
        problems += [f"{path.name}: '{f.id}' has no answer"
                     for f in found.findings if f.answer is None]
        problems += [f"{path.name}: '{f.id}' is {f.answer} without a reason"
                     for f in found.findings if f.answer in ("rejected", "engine_gap")
                     and not f.reason]
    if all(c == trace.converter for c in checkers) and not problems:
        problems.append("no checker other than the converter's own model has looked")
    problems += [f"id '{i}' is used twice" for i in sorted(set(ids)) if ids.count(i) > 1]
    problems += [f"play flag of {p.date} points at '{p.cause}', which is no call or finding"
                 for p in trace.play_flags if p.cause is not None and p.cause not in ids]
    return problems
