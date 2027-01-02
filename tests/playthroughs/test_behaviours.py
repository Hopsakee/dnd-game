"""Each behaviour of BUILD_PLAN 8.1 in a whole game: its scenario, played by script."""

from .test_playthroughs import play


def _events(game, *types):
    return [e for t in game.session.turns for e in t.events if e.type in types]


def test_scenario_archers_shoot_and_slip_away_while_the_other_closes_in():
    lines = ["go east"] + ["attack archer"] * 6 + ["attack snag"] * 6 + ["take banner"]
    _, _, game, text = play("scenarios/archers", lines, seed=1)
    moves = [(e.actor_id, e.in_reach) for e in _events(game, "distance_changed")]
    assert moves[:2] == [("hero", True), ("archer", False)]  # the hero closes in, it slips away
    used = {(e.actor_id, e.attack_name) for e in _events(game, "attack_rolled")}
    assert ("archer", "Shortbow") in used and ("archer", "Scimitar") not in used
    assert ("brawler", "Shortbow") not in used
    assert "Goblin Warrior (at a distance)" in text
    assert play("scenarios/archers", lines, seed=0)[0] == "won"


def test_scenario_ambush_surprises_only_from_good_cover():
    lines = ["go north"] + ["attack lurker"] * 5 + ["take horn"]
    outcome, _, game, _ = play("scenarios/ambush", lines, seed=6)
    assert outcome == "won"
    assert _events(game, "combat_started")[0].ambushers == ["lurker"]
    strikes = [e for e in _events(game, "attack_rolled") if e.actor_id == "lurker"]
    assert [s.roll_mode for s in strikes][:2] == ["advantage", None]
    _, _, game, _ = play("scenarios/ambush", ["go east"], seed=0)
    assert _events(game, "combat_started")[0].ambushers == []


def test_scenario_coward_flees_without_the_key_and_the_captain_surrenders():
    lines = (["go east"] + ["attack lookout"] * 8 + ["take key", "go west", "unlock north",
             "go north"] + ["attack captain"] * 4 + ["look", "ask captain chest"])
    outcome, events, _, text = play("scenarios/coward_and_captain", lines, seed=5)
    assert outcome == "won"
    assert events.index("creature_fled") < events.index("creature_surrendered")
    assert "creature_died" not in events
    assert "Lookout flees. The Brass Key falls to the floor." in text
    assert "Captain Brume (has surrendered)" in text


def test_scenario_wolf_pack_bites_with_advantage_until_one_is_left():
    lines = ["go east"] + ["attack wolf"] * 9 + ["take collar"]
    outcome, events, game, _ = play("scenarios/wolf_pack", lines, seed=1)
    assert outcome == "won"
    seen = _events(game, "attack_rolled", "creature_died")
    first_death = next(i for i, e in enumerate(seen) if e.type == "creature_died")
    bites = [(i < first_death, e.roll_mode) for i, e in enumerate(seen)
             if e.type == "attack_rolled" and e.actor_id != "hero"]
    assert set(bites) == {(True, "advantage"), (False, None)}
