"""eval: a conversion against its gold, field by field, as precision (how much
of what it wrote is right) and recall (how much of the gold it found)."""

import re
import shutil

from adventure_ingest.evaluate import evaluate, evaluate_sorting

from .conftest import GOLD, Folder


def test_the_gold_against_itself_scores_full_marks():
    report = evaluate(GOLD, GOLD)
    assert {name: (s.precision, s.recall) for name, s in report.items()} == {
        name: (1.0, 1.0) for name in ("locations", "links", "monsters", "items", "locks",
                                      "checks", "hazards", "goal", "stat blocks",
                                      "map places", "map openings")}


def test_a_conversion_that_misses_the_talk_and_misjudges_the_stuck_door(gold):
    def change(adventure):
        grist = next(e for e in adventure["entities"] if e["id"] == "old_grist")
        del grist["checks"]
        for lock in adventure["locks"]:
            if lock["exit"] in ("3b", "c5c"):
                lock["force_dc"] = 10
    gold.edit("adventure.yaml", change)
    report = evaluate(gold.path, GOLD)
    checks, locks = report["checks"], report["locks"]
    assert (checks.precision, checks.recall) == (1.0, 5 / 7)
    assert checks.missing == ["CHA (persuasion) DC 15 at room3, after defeating 2",
                              "earned by talk at room3, tells something"]
    assert (locks.precision, locks.recall) == (6 / 8, 6 / 8)
    assert locks.extra == ["3b: force DC 10", "c5c: force DC 10"]


def test_items_are_compared_by_what_and_where_not_by_their_names(gold):
    gold.edit("adventure.yaml", lambda a: [i.update(id=f"thing_{n}", name=f"Thing {n}")
                                           for n, i in enumerate(a["items"])])
    gold.edit("adventure.yaml", lambda a: a.update(locks=[
        {**lock, "key": "thing_3"} if "key" in lock else lock for lock in a["locks"]]))
    score = evaluate(gold.path, GOLD)["items"]
    assert (score.precision, score.recall) == (1.0, 1.0)


def test_a_map_that_folds_a_corridor_away(gold):
    def fold_c2(m):
        del m["locations"]["c2"]
        rooms = m["locations"]
        rooms["room1"]["openings"][1].update(meets="4a")
        rooms["room4"]["openings"][0].update(meets="1b")
    gold.edit("map.yaml", fold_c2)
    score = evaluate(gold.path, GOLD)["map openings"]
    # 24 gold openings, off the map too: c2a and c2b gone, 1b and 4a now meet each other.
    assert (score.precision, score.recall) == (20 / 22, 20 / 24)
    assert score.missing == ["1b archway meets c2a", "4a archway meets c2b",
                             "c2a archway meets 1b", "c2b archway meets 4a"]
    assert score.extra == ["1b archway meets 4a", "4a archway meets 1b"]


def _renumber(gold: Folder, names: dict[str, str]) -> None:
    """The corridors under other numbers, as when an earlier one was cut in two."""
    def name(text: str) -> str:
        return re.sub(r"\bc\d+(?=\b|[a-z_])", lambda m: names.get(m[0], m[0]), text)
    for file in ("adventure.yaml", "map.yaml"):
        (gold.path / file).write_text(name((gold.path / file).read_text()))


def test_a_corridor_is_known_by_its_place_on_the_map_not_by_its_number(gold):
    _renumber(gold, {"c3": "c4", "c4": "c5", "c5": "c6", "c6": "c3"})
    report = evaluate(gold.path, GOLD)
    assert all((s.precision, s.recall) == (1.0, 1.0) for s in report.values())
    assert all(s.right for s in evaluate_sorting(gold.path, GOLD))


def test_a_corridor_the_gold_does_not_have_is_one_extra(gold):
    def cut(m):  # the one cell of c6 north of c5's row becomes a corridor of its own
        m["locations"]["c6"]["cells"] = [[9, 12, 9, 13]]
        m["locations"]["c7"] = {"cells": [[9, 11, 9, 11]]}
    gold.edit("map.yaml", cut)
    places = evaluate(gold.path, GOLD)["map places"]
    assert (places.missing, places.extra) == ([], ["extra_c7"])


def test_a_place_inside_a_corridor_moves_with_it(gold):
    def ledge(adventure):
        corridor = next(loc for loc in adventure["locations"] if loc["id"] == "c3")
        corridor["exits"].append({"id": "c3_up", "to": "c3_ledge", "direction": "up"})
        adventure["locations"].append({
            "id": "c3_ledge", "name": "Ledge", "description": "A ledge.", "within": "c3",
            "exits": [{"id": "c3_ledge_down", "to": "c3", "direction": "down"}]})
    gold.edit("adventure.yaml", ledge)
    other = Folder(gold.path.with_name("other"))
    shutil.copytree(gold.path, other.path)
    _renumber(other, {"c3": "c4", "c4": "c3"})
    assert all((s.precision, s.recall) == (1.0, 1.0)
               for s in evaluate(other.path, gold.path).values())
