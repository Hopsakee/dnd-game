"""assemble cuts a party's fights down to one level-1 hero (BUILD_PLAN 8.5): the
test book as if it had been written for more heroes."""

import pytest
import yaml

from adventure_ingest.assemble import assemble
from adventure_ingest.check import check
from adventure_ingest.scale import Tables, softer, weaken
from adventure_ingest.verify import verify
from evals.fights import win_rates
from solo_dm.core.state.models import AttackProfile, CreatureStatBlock

from .conftest import SRD, load_adventure


def _written_for(stages, heroes, level=1, more=()):
    stages.edit("creatures.yaml", lambda c: (
        c.update(written_for={"heroes": heroes, "level": level}), c["creatures"].extend(more)))
    return stages.path


def _goblins(n, place="room4"):
    return [{"id": f"extra_{i}", "srd_ref": "goblin_warrior", "location": place,
             "attitude": "hostile"} for i in range(n)]


def _who(path, place="room4"):
    return [(e.id, e.srd_ref) for e in load_adventure(path / "adventure.yaml").entities
            if e.location == place]


def test_a_book_for_one_hero_stays_as_it_is(stages):
    assert assemble(stages.path, SRD) == []
    assert _who(stages.path) == [("goblin_1", "goblin_warrior"), ("goblin_2", "goblin_warrior")]
    assert not (stages.path / "scale.md").exists()


def test_a_party_of_fours_goblins_become_one_and_the_key_stays(stages):
    """Two goblins are a low encounter for four; low for one hero is 50 XP."""
    path = _written_for(stages, 4)
    assert assemble(path, SRD) == []
    assert _who(path) == [("goblin_1", "goblin_warrior")]  # he carries the iron key
    grist = next(e for e in load_adventure(path / "adventure.yaml").entities
                 if e.id == "old_grist")
    assert grist.checks[0].requires.defeated == ("goblin_1",)
    assert verify(path, SRD) == []


def test_a_harder_fight_stays_harder(stages):
    """Seven goblins are 350 XP: high for four heroes, so 100 XP for one."""
    path = _written_for(stages, 4, more=_goblins(5))
    assert assemble(path, SRD) == []
    assert _who(path) == [("goblin_1", "goblin_warrior"), ("goblin_2", "goblin_warrior")]


def test_someone_the_story_needs_is_weakened_not_removed(stages):
    path = _written_for(stages, 4)
    assert assemble(path, SRD) == []
    assert _who(path, "room3") == [("old_grist", "old_grist_solo_room3")]
    book = CreatureStatBlock.model_validate(stages.read("creatures/old_grist.yaml"))
    here = CreatureStatBlock.model_validate(stages.read("creatures/old_grist_solo_room3.yaml"))
    assert (book.hit_points, here.hit_points) == (16, 11)
    assert (here.challenge_rating, here.armor_class) == ("1/4", book.armor_class)
    assert here.attacks[0].damage_dice == "1d8" and here.attacks[0].damage_modifier == 0


@pytest.mark.parametrize("heroes, level, extra", [(4, 1, 0), (5, 1, 6), (5, 3, 9), (3, 2, 1)])
def test_no_encounter_costs_more_than_one_heros_budget(stages, heroes, level, extra):
    path = _written_for(stages, heroes, level, _goblins(extra))
    assert assemble(path, SRD) == []
    tables = Tables.load(SRD)
    for line in (path / "scale.md").read_text().splitlines()[6:]:
        _, _, difficulty, budget, _, _, _, xp, _ = [cell.strip() for cell in line.split("|")]
        assert int(xp) <= int(budget) == tables.budget[1][difficulty]


def test_the_same_book_gives_the_same_result_twice(stages):
    path = _written_for(stages, 5, more=_goblins(4))
    assemble(path, SRD)
    first = (path / "adventure.yaml").read_text()
    assemble(path, SRD)
    assert (path / "adventure.yaml").read_text() == first


def test_a_book_must_say_who_it_was_written_for(stages):
    stages.edit("creatures.yaml", lambda c: c.pop("written_for"))
    assert check("creatures", stages.path, SRD) == [
        "creatures.yaml: Field required at written_for"]


def test_nothing_of_an_earlier_run_stays_behind(stages):
    path = _written_for(stages, 4)
    assert assemble(path, SRD) == [] and (path / "scale.md").exists()
    _written_for(stages, 1)
    assert assemble(path, SRD) == []
    assert not (path / "scale.md").exists()
    assert [p.name for p in (path / "creatures").iterdir()] == ["old_grist.yaml"]


def test_a_creature_without_a_challenge_rating_stops_it(stages):
    path = _written_for(stages, 5)
    stages.edit("creatures/old_grist.yaml", lambda b: b.pop("challenge_rating"))
    problem = ["stat block 'old_grist' has no challenge_rating up to 10"]
    assert check("creatures", path, SRD) == problem
    assert assemble(path, SRD) == problem


def test_an_ogre_for_one_hero():
    """CR 2 (450 XP) cut to 100: both how long it lasts and how hard it hits."""
    ogre = CreatureStatBlock.model_validate(yaml.safe_load("""
        {stat_block_id: ogre, name: Ogre, armor_class: 11, hit_points: 68, initiative_bonus: -1,
         challenge_rating: "2",
         abilities: {STR: 19, DEX: 8, CON: 16, INT: 5, WIS: 7, CHA: 7},
         attacks: [{name: Greatclub, attack_bonus: 6, damage_dice: 2d8, damage_modifier: 4,
                    damage_type: bludgeoning}]}"""))
    small = weaken(ogre, 100 / 450, "room1", Tables.load(SRD))
    assert (small.hit_points, small.challenge_rating) == (32, "1/2")
    hit = small.attacks[0]
    assert (hit.damage_dice, hit.damage_modifier) == ("2d4", 1)  # 6 on average, was 13


def test_a_hit_never_grows_when_it_is_made_softer():
    bite = AttackProfile(name="Bite", attack_bonus=4, damage_dice="1d4", damage_modifier=-1,
                         damage_type="piercing")
    assert softer(bite, 0.5).damage_dice == "1d4"
    assert softer(bite, 0.5).damage_modifier <= -1


def test_one_hero_can_win_the_scaled_fight_and_not_the_partys(stages):
    """Played out with the game's own rules: evals/fights.py."""
    path = _written_for(stages, 1, more=_goblins(4))  # as the book has it
    assert assemble(path, SRD) == []
    assert win_rates(path, runs=60)["room4"] < 0.1
    _written_for(stages, 5)
    assert assemble(path, SRD) == []
    assert all(rate > 0.7 for rate in win_rates(path, runs=60).values())
