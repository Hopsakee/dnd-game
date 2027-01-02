"""eval, the second half: is each fact of the book read aloud, earned or never
told, as the gold's sorting.yaml has it (BUILD_PLAN 8.3)?"""

from adventure_ingest.evaluate import evaluate_sorting
from adventure_ingest.verify import verify

from .conftest import AZZINAX, GOLD, SRD, load_adventure, needs_azzinax


def _wrong(conversion, gold=GOLD):
    return {s.fact.fact: s.told for s in evaluate_sorting(conversion, gold) if not s.right}


def test_the_gold_tells_every_fact_as_its_own_list_says():
    assert len(evaluate_sorting(GOLD, GOLD)) == 13
    assert _wrong(GOLD) == {}


@needs_azzinax
def test_the_gold_azzinax_tells_every_fact_as_its_own_list_says():
    assert evaluate_sorting(AZZINAX, AZZINAX)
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
        adventure["locations"][0]["description"] = "A muddy yard."
    gold.edit("adventure.yaml", hide)
    assert _wrong(gold.path) == {"the hatch to the cellar": "earned"}  # Wenna tells it


def test_a_gold_without_a_list_is_not_scored(gold):
    (gold.path / "sorting.yaml").unlink()
    assert evaluate_sorting(GOLD, gold.path) == []


def test_verify_holds_a_conversion_to_its_own_list(gold):
    """What a spoiler-free comment became: it fails until the text is moved, and
    never prints the text itself."""
    assert verify(gold.path, SRD) == []

    def add(sorting):
        sorting["facts"] += [
            {"fact": "x", "kind": "earned", "at": "yard", "words": "hatch|trapdoor"},
            {"fact": "y", "kind": "never_told", "at": "attic", "words": "z"}]
    gold.edit("sorting.yaml", add)
    assert verify(gold.path, SRD) == [
        "sorting.yaml: fact 14 at 'yard' is read_aloud, and should be earned",
        "sorting.yaml: fact 15 is at 'attic', which is no place"]


def test_verify_says_which_expression_is_broken(gold):
    gold.edit("sorting.yaml", lambda s: s["facts"][0].update(words="what (now"))
    [problem] = verify(gold.path, SRD)
    assert problem.startswith("sorting.yaml:") and problem.endswith("at facts.0.words")
    assert "what (now" not in problem


def test_a_conversion_that_lacks_a_place_is_scored_not_stopped(gold):
    """An imperfect conversion may miss a room the gold has facts about."""
    from adventure_ingest.sorting import load_sorting, where_told

    adventure = load_adventure(gold.path / "adventure.yaml")
    yard = next(f for f in load_sorting(GOLD) if "hatch" in f.words)
    assert where_told(adventure, yard) == "read_aloud"
    assert where_told(adventure, yard.model_copy(update={"at": "no_such_room"})) == "never_told"


def test_verify_finds_a_strangers_name_before_it_is_told(gold):
    def name_her(adventure):
        her = next(e for e in adventure["entities"] if e["id"] == "young_woman")
        her.update(id="wenna", activity="waits; Wenna is her name")
    gold.edit("adventure.yaml", name_her)
    found = [p for p in verify(gold.path, SRD) if "stranger" in p]
    assert found == ["the id 'wenna' holds the name of a stranger",
                     "the activity of 'wenna' holds the name of the stranger 'wenna'"]
