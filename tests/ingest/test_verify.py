"""verify, the hard gate (BUILD_PLAN M8): the converter is not done until its
adventure passes."""

from adventure_ingest.verify import verify

from .conftest import AZZINAX, GOLD, SRD, needs_azzinax


def test_the_test_books_gold_passes():
    assert verify(GOLD, SRD) == []


def test_a_dc_in_what_the_player_reads(gold):
    gold.edit("adventure.yaml", lambda a: a["items"][0].update(
        description="A flask; asking for money instead is DC 5."))
    gold.edit("adventure.yaml", lambda a: a["locations"][2]["checks"][0]["on_success"].update(
        reveals="The stone turns (dc 12)."))
    gold.edit("adventure.yaml", lambda a: a.update(guardian={"name": "Spirit (DC 9)"}))
    problems = verify(gold.path, SRD)
    assert "'healing_potion' tells the player a difficulty: 'DC'" in problems
    assert "'turn_millstone' tells the player a difficulty: 'dc'" in problems
    assert "'millers_cellar' tells the player a difficulty: 'DC'" in problems


def drop_exits(*exit_ids):
    def change(adventure):
        for location in adventure["locations"]:
            location["exits"] = [e for e in location["exits"] if e["id"] not in exit_ids]
    return change


def test_a_location_no_way_leads_to_is_unreachable(gold):
    gold.edit("adventure.yaml", drop_exits("c4c", "c5b"))
    assert "'c6' cannot be reached from 'yard'" in verify(gold.path, SRD)


def test_a_key_behind_the_door_it_opens(gold):
    def change(adventure):
        key = next(i for i in adventure["items"] if i["id"] == "iron_key")
        del key["carried_by"]
        key["location"] = "room3"
        adventure["locks"] = [lock for lock in adventure["locks"] if lock["exit"] in ("2b", "c1b")]
        adventure["locks"] += [{"exit": e, "key": "iron_key"} for e in ("3b", "c5c", "3a", "c3b")]
    gold.edit("adventure.yaml", change)
    assert "key 'iron_key' lies behind a lock it opens" in verify(gold.path, SRD)


def test_a_door_locked_on_one_side_only(gold):
    gold.edit("adventure.yaml", lambda a: a.update(
        locks=[lock for lock in a["locks"] if lock["exit"] != "c3b"]))
    assert "'3a' is locked but its other side 'c3b' is not" in verify(gold.path, SRD)


def test_the_two_sides_of_a_door_locked_differently(gold):
    gold.edit("adventure.yaml", lambda a: lock(a, "c5c").update(force_dc=10))
    assert "the two sides of '3b' and 'c5c' are locked differently" in verify(gold.path, SRD)


def test_a_win_nobody_can_reach(gold):
    def change(adventure):
        for lock in adventure["locks"]:
            if lock["exit"] in ("3b", "c5c"):
                lock.pop("force_dc")
                lock["opens_on_flag"] = "millstone_turned"
        next(loc for loc in adventure["locations"] if loc["id"] == "room2")["checks"][0]["dc"] = 12
        next(i for i in adventure["items"] if i["id"] == "iron_key").update(carried_by="old_grist")
    gold.edit("adventure.yaml", change)
    assert "win flag 'ledger_returned' cannot be set" in verify(gold.path, SRD)


def test_a_monster_without_a_stat_block(gold):
    gold.edit("adventure.yaml", lambda a: a["entities"][0].update(srd_ref="giant_rat"))
    assert "'goblin_1' has no stat block 'giant_rat'" in verify(gold.path, SRD)


def test_an_obstacle_beyond_a_level_one_hero(gold):
    gold.edit("adventure.yaml", lambda a: lock(a, "c5c").update(force_dc=26))
    gold.edit("adventure.yaml", lambda a: lock(a, "3b").update(force_dc=26))
    assert ("'3b' needs DC 26 to force; the Fighter alone rolls 25 at most, and there is no "
            "other way" in verify(gold.path, SRD))


# A book for a party shares its skills out; one Fighter has INT 8 and no Arcana.

def test_a_check_for_the_partys_wizard_is_beyond_one_fighter(gold):
    def arcane_millstone(adventure):
        room2 = next(loc for loc in adventure["locations"] if loc["id"] == "room2")
        room2["checks"][0].update(ability="INT", skill="arcana", dc=20)
    gold.edit("adventure.yaml", arcane_millstone)
    assert ["'turn_millstone' needs DC 20 to succeed; the Fighter alone rolls 19 at most, and "
            "there is no other way"] == verify(gold.path, SRD)


def test_a_lock_too_hard_to_pick_is_fine_while_its_key_can_be_had(gold):
    def hard_lock(adventure):
        for side in ("2b", "c1b"):
            lock(adventure, side).update(pick_dc=25)
    gold.edit("adventure.yaml", hard_lock)
    assert verify(gold.path, SRD) == []
    gold.edit("adventure.yaml", lambda a: [lock(a, s).pop("key") for s in ("2b", "c1b")])
    assert any("'c1b' needs DC 25 to pick; the Fighter alone rolls 22" in p
               for p in verify(gold.path, SRD))


def test_a_key_hidden_too_well_is_beyond_one_fighter(gold):
    def hide_the_key(adventure):
        key = next(i for i in adventure["items"] if i["id"] == "iron_key")
        del key["carried_by"]
        key.update(location="room4", hidden={"dc": 24})
    gold.edit("adventure.yaml", hide_the_key)
    assert any("'iron_key' needs DC 24 to find" in p for p in verify(gold.path, SRD))


def test_an_opening_on_the_map_without_its_exit(gold):
    gold.edit("adventure.yaml", drop_exits("c4c"))
    assert "opening 'c4c' on the map is no exit of 'c4'" in verify(gold.path, SRD)


def test_an_exit_whose_door_disagrees_with_the_map(gold):
    gold.edit("adventure.yaml", lambda a: a["locations"][1]["exits"][0].update(door=False))
    assert "exit '1a' is a door on the map but not in adventure.yaml" in verify(gold.path, SRD)


def test_an_exit_leading_elsewhere_than_the_map_says(gold):
    gold.edit("adventure.yaml", lambda a: a["locations"][1]["exits"][1].update(to="room4"))
    assert "exit '1b' leads to 'room4', but on the map it meets 'c2a' in 'c2'" in verify(
        gold.path, SRD)


@needs_azzinax
def test_the_gold_azzinax_passes():
    assert verify(AZZINAX, SRD) == []


def lock(adventure, exit_id):
    return next(x for x in adventure["locks"] if x["exit"] == exit_id)


# M8.5: guards. The ledger can only be taken once a goblin is dead, and that
# goblin stands where no way leads: only the guard keeps the win out of reach.

def test_a_guard_on_a_creature_out_of_reach_keeps_the_win_out_of_reach(gold):
    def change(adventure):
        next(e for e in adventure["entities"] if e["id"] == "goblin_2")["location"] = "c6"
        ledger = next(i for i in adventure["items"] if i["id"] == "millers_ledger")
        ledger["requires"] = {"defeated": ["goblin_2"]}
        grist = next(e for e in adventure["entities"] if e["id"] == "old_grist")
        grist["checks"][0]["requires"] = {"defeated": ["goblin_2"]}
    gold.edit("adventure.yaml", drop_exits("c4c", "c5b"))
    assert "win flag 'ledger_returned' cannot be set" not in verify(gold.path, SRD)
    gold.edit("adventure.yaml", change)
    assert "win flag 'ledger_returned' cannot be set" in verify(gold.path, SRD)
