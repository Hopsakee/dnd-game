"""FakeLLM: a keyword interpreter and placeholder narrator, so the game runs
with no model (M2) and playthroughs are free and deterministic."""

import re
from typing import Any

from solo_dm.core.ports import LLMPort
from solo_dm.core.turn.outcome import TurnOutcome
from solo_dm.core.turn.player_view import place_in_prose
from solo_dm.core.turn.scene import COINS_ID, NarratorScene, PerceivedScene, SceneContext

# Checked in order, and each entry is a regex: "take" comes before "unlock" so
# that "pick up the key" is not read as "pick the lock", and "use ... key" means
# unlocking, the only thing a key does in this engine.
VERBS = [
    ("take", ["take", "grab", "get", "pick up"]),
    ("unlock", ["unlock", "pick the lock", "pick lock", "pick", r"use\b.*\bkey"]),
    ("taunt", ["taunt", "provoke"]),
    ("wield", ["wield", "draw", "switch to", "equip", "ready"]),
    ("use_item", ["use", "drink", "quaff", "toss", "throw", "pay", "spend"]),
    ("attack", ["attack", "hit", "fight", "kill", "strike", "stab"]),
    ("open", ["open", "force", "break", "kick", "shove"]),  # a stuck door is forced open
    ("search", ["search", "loot", "frisk", "rummage"]),
    ("examine", ["examine", "inspect", "study"]),
    ("look", ["look"]),
    ("talk", ["ask", "greet", "speak", "talk to"]),
    ("move", ["go", "move", "walk", "head", "run", "enter", "north", "south", "east", "west"]),
]
STOPWORDS = {"the", "a", "an", "to", "at", "of"}
MONEY = {"coin", "coins", "money", "silver", "gold", "copper", "pay"}
# Actions with no rule of their own become an ability check (plan 3.7): the
# interpreter picks ability, skill and task category; Python sets the DC.
CHECKS = [
    (["persuade", "convince", "talk", "bribe", "charm"], "CHA", "persuasion"),
    (["intimidate", "threaten"], "CHA", "intimidation"),
    (["climb", "jump", "swim"], "STR", "athletics"),
    (["balance", "leap", "swing", "tumble"], "DEX", "acrobatics"),
    (["free", "rescue", "untie"], "DEX", None),
]


class FakeLLM(LLMPort):
    def interpret(
        self, player_input: str, scene: SceneContext, previous_error: str | None = None
    ) -> dict[str, Any]:
        text = player_input.lower()
        words = set(re.findall(r"[a-z]+", text)) - STOPWORDS
        action = next(
            (a for a, verbs in VERBS if any(re.search(rf"\b{v}\b", text) for v in verbs)),
            "other",
        )
        intent: dict[str, Any] = {"action": action, "approach": player_input}
        check = next((c for c in CHECKS if action == "other" and words & set(c[0])), None)
        if check:
            action = "ability_check"
            intent |= {"action": action, "ability": check[1], "skill": check[2],
                       "task_category": "medium"}
        target = _target(action, words, scene)
        if target and action in ("use_item", "wield"):
            intent["item_id"] = target
        elif target:
            intent["target_id"] = target
        return intent

    def narrate(self, outcome: TurnOutcome, scene: NarratorScene) -> str:
        if outcome.blocked:
            return outcome.blocked
        names = _names(scene) | {e.actor_id: e.name for e in outcome.events
                                 if e.type == "creature_fled"}
        lines = [_describe(e, names, scene) for e in outcome.events]
        if outcome.action == "search" and not any(
            e.type in ("hidden_found", "body_searched") for e in outcome.events
        ):
            lines.append("You find nothing.")
        if outcome.arrived:
            lines.append(place_in_prose(scene))
        return " ".join(line for line in lines if line) or "Nothing much happens."


def _matches(words: set[str], *labels: str | None) -> bool:
    return any(words & set(re.findall(r"[a-z]+", label.lower())) for label in labels if label)


def _target(action: str, words: set[str], scene: SceneContext) -> str | None:
    if earned := _earned_by(action, words, scene):
        return earned[0]
    if action in ("move", "unlock", "open"):
        found = [e.exit_id for e in scene.exits if _matches(words, e.direction, e.leads_to)]
        if not found and action != "move":
            found = [e.exit_id for e in scene.exits if e.locked or e.stuck]
    elif action in ("attack", "taunt"):
        alive = [c for c in scene.creatures if c.alive]
        found = [c.creature_id for c in alive if _matches(words, c.creature_id, c.name)]
        if not found and len(alive) == 1:
            found = [alive[0].creature_id]
    elif action == "examine":
        found = [i.item_id for i in scene.items if _matches(words, i.item_id, i.name)]
        found += [c.creature_id for c in scene.creatures if _matches(words, c.creature_id, c.name)]
    elif action == "search":
        # "search" alone searches the room; "search the goblin" or "search the
        # body" searches a creature (resolution refuses a living one).
        found = [c.creature_id for c in scene.creatures if _matches(words, c.creature_id, c.name)]
        dead = [c.creature_id for c in scene.creatures if not c.alive]
        if not found and words & {"body", "corpse"} and len(dead) == 1:
            found = dead
    elif action == "ability_check":
        found = [c.creature_id for c in scene.creatures
                 if c.alive and _matches(words, c.creature_id, c.name)]
        # An attempt at a challenge: the aimed-at creature's, or the place's.
        aimed = found[0] if found else None
        found = [c.challenge_id for c in scene.challenges if c.creature_id == aimed] or found
    elif action == "talk":
        found = [c.creature_id for c in scene.creatures if _matches(words, c.creature_id, c.name)]
        found += [c.companion_id for c in scene.companions if _matches(words, c.name)]
    elif action == "wield":
        found = [w.weapon_id for m in scene.party for w in m.weapons
                 if _matches(words, w.weapon_id, w.name)]
    elif action == "use_item":
        held = [i.item_id for m in scene.party for i in m.inventory]
        found = [i.item_id for m in scene.party for i in m.inventory
                 if i.item_id != COINS_ID and _matches(words, i.item_id, i.name)]
        found += [COINS_ID] if words & MONEY and COINS_ID in held else []
    elif action == "take":
        found = [i.item_id for i in scene.items if _matches(words, i.item_id, i.name)]
    else:
        found = []
    return found[0] if found else None


def _earned_by(action: str, words: set[str], scene: SceneContext) -> list[str]:
    """Goals this action earns (M8.6) that share a word with the input, other
    than a creature's name: "greet Wenna" is not asking her for anything."""
    people = {w for c in scene.creatures for w in re.findall(r"[a-z]+", c.name.lower())}
    return [c.challenge_id for c in scene.challenges
            if c.by == action and _matches(words - people - {action, "ask"}, c.goal)]


def _names(scene: PerceivedScene) -> dict[str, str]:
    names = {c.creature_id: c.name for c in scene.creatures}
    names |= {m.character_id: m.name for m in scene.party}
    names |= {i.item_id: i.name for i in scene.items}
    names |= {i.item_id: i.name for m in scene.party for i in m.inventory}
    names |= {h.hazard_id: h.name for h in scene.hazards}
    names |= {w.weapon_id: w.name for m in scene.party for w in m.weapons}
    return names


def _left(event, names: dict[str, str]) -> list[str]:
    return [f"The {names[i]} falls to the floor." for i in event.item_ids]


def _describe(event, names: dict[str, str], scene: PerceivedScene) -> str:
    actor = names.get(event.actor_id or "", "")
    match event.type:
        case "moved_to":
            return f"You enter the {scene.location_name}."
        case "combat_started":
            order = ", ".join(names[c] for c in event.turn_order)
            return f"Combat! Initiative order: {order}."
        case "attack_rolled":
            result = "critically hits" if event.critical else "hits" if event.hit else "misses"
            return f"{actor} attacks {names[event.target_id]} and {result}."
        case "damage_dealt":
            return f"{names[event.target_id]} takes {event.amount} {event.damage_type} damage."
        case "distance_changed":
            creature = names[event.target_id]
            if not event.in_reach:
                return f"{creature} slips out of reach."
            return f"{actor} closes in." if event.actor_id == event.target_id else (
                f"{actor} closes in on {creature}.")
        case "creature_fled":
            return " ".join([f"{actor} flees.", *_left(event, names)])
        case "creature_surrendered":
            return " ".join([f"{actor} surrenders.", *_left(event, names)])
        case "creature_drawn":
            return f"{actor} draws {names[event.target_id]} away."
        case "creature_died":
            return f"{names[event.target_id]} dies."
        case "character_defeated":
            return f"{names[event.target_id]} falls."
        case "combat_ended":
            return "The fight is over."
        case "check_rolled" if event.skill == "perception":
            return f"{actor} searches (rolls {event.total})."
        case "hazard_sprung":
            return f"{event.name}!"
        case "condition_gained":
            return f"The {event.source} leaves {names[event.target_id]} unsteady."
        case "saving_throw_rolled":
            result = "dodges" if event.success else "fails to dodge"
            return f"{actor} {result} (rolls {event.total})."
        case "quest_flag_set":
            return "That worked."
        case "check_rolled":
            return f"{actor} tries (rolls {event.total}): " + (
                "success." if event.success else "failure."
            )
        case "door_unlocked" if event.method == "mechanism":
            return "Somewhere a door grinds open."
        case "item_used":
            return f"{actor} uses the {event.name}."
        case "healed":
            return f"{names[event.target_id]} regains {event.amount} hit points."
        case "guardian_rescued":
            return f"{event.guardian} pulls {names[event.target_id]} back from the brink!"
        case "door_unlocked" if event.method == "forced":
            return "The door gives way with a crack."
        case "door_unlocked":
            return "The lock clicks open."
        case "hidden_found":
            exit_ = next((e for e in scene.exits if e.exit_id == event.target_id), None)
            thing = f"a hidden way {exit_.direction}" if exit_ else f"the {names[event.target_id]}"
            verb = "notice" if event.method == "passive" else "find"
            return f"You {verb} {thing}."
        case "body_searched":
            body = names[event.target_id]
            if not event.item_ids:
                return f"You find nothing on the {body}."
            return f"On the {body} you find: " + ", ".join(names[i] for i in event.item_ids) + "."
        case "coins_taken":
            return f"{actor} pockets the {event.name}: {event.coins}."
        case "coins_spent":
            return f"{actor} spends {event.coins}."
        case "weapon_wielded":
            return f"{actor} takes the {event.name} in hand."
        case "item_taken":
            return f"{actor} takes the {names[event.item_id]}."
        case "adventure_won":
            return "You have won the adventure!"
        case "adventure_lost":
            return "The adventure is lost."
        case _:
            return ""
