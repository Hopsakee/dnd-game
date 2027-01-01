"""eval, the second half: is each fact of the book read aloud, earned or never
told, as the gold's sorting.yaml has it (BUILD_PLAN 8.3)?"""

from adventure_ingest.evaluate import evaluate_sorting

from .conftest import AZZINAX, GOLD, needs_azzinax


def _wrong(conversion, gold=GOLD):
    return {s.fact.fact: s.told for s in evaluate_sorting(conversion, gold) if not s.right}


def test_the_gold_tells_every_fact_as_its_own_list_says():
    assert len(evaluate_sorting(GOLD, GOLD)) == 12
    assert _wrong(GOLD) == {}


@needs_azzinax
def test_the_gold_azzinax_tells_every_fact_as_its_own_list_says():
    assert len(evaluate_sorting(AZZINAX, AZZINAX)) == 20
    assert _wrong(AZZINAX, AZZINAX) == {}


def test_a_secret_in_a_description_is_found(gold):
    """As in Jelle's play test: the yard told that Wenna pays if asked."""
    def tell(adventure):
        adventure["locations"][0]["description"] += " She has five silver if you press her."
    gold.edit("adventure.yaml", tell)
    assert _wrong(gold.path) == {"Wenna pays if asked": "read_aloud"}


def test_an_earned_text_left_out_is_found(gold):
    def drop(adventure):
        room2 = next(loc for loc in adventure["locations"] if loc["id"] == "room2")
        room2["checks"] = [c for c in room2["checks"] if c["id"] != "study_millstone"]
    gold.edit("adventure.yaml", drop)
    assert _wrong(gold.path) == {"the millstone is joined to a rod": "never_told"}


def test_what_everyone_sees_held_back_is_found(gold):
    def hide(adventure):
        for item in adventure["items"]:
            if item["id"] == "healing_potion":
                item["hidden"] = {"dc": 10}
    gold.edit("adventure.yaml", hide)
    assert _wrong(gold.path) == {"Wenna offers a potion": "earned"}


def test_a_gold_without_a_list_is_not_scored(gold):
    (gold.path / "sorting.yaml").unlink()
    assert evaluate_sorting(GOLD, gold.path) == []
