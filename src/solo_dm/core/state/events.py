"""Events: the only way state changes. Rolls are recorded inside events so a
replay of the log reproduces the game without dice."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from solo_dm.core.state.models import Ability, Attitude, Coins, Weapon


class Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: int = 1
    actor_id: str | None = None


class CheckRolled(Event):
    type: Literal["check_rolled"] = "check_rolled"
    ability: Ability
    skill: str | None
    d20: int
    modifier: int
    dc: int
    total: int
    success: bool
    # Every die rolled (two with advantage or disadvantage), the mode, and a
    # condition this roll used up (M8.5).
    d20_rolls: list[int] = []
    roll_mode: Literal["advantage", "disadvantage"] | None = None
    ends_condition: str | None = None


class SavingThrowRolled(Event):
    type: Literal["saving_throw_rolled"] = "saving_throw_rolled"
    ability: Ability
    d20: int
    modifier: int
    dc: int
    total: int
    success: bool
    # Every die rolled (two with advantage or disadvantage), the mode, and a
    # condition this roll used up (M8.5).
    d20_rolls: list[int] = []
    roll_mode: Literal["advantage", "disadvantage"] | None = None
    ends_condition: str | None = None


class AttackRolled(Event):
    type: Literal["attack_rolled"] = "attack_rolled"
    target_id: str
    attack_name: str
    d20: int
    attack_bonus: int
    target_armor_class: int
    hit: bool
    critical: bool
    # Every die rolled (two with advantage or disadvantage), the mode, and a
    # condition this roll used up (M8.5).
    d20_rolls: list[int] = []
    roll_mode: Literal["advantage", "disadvantage"] | None = None
    ends_condition: str | None = None
    opportunity: bool = False  # a strike at someone who leaves its reach


class DamageDealt(Event):
    type: Literal["damage_dealt"] = "damage_dealt"
    target_id: str
    rolls: list[int]
    modifier: int
    amount: int
    damage_type: str
    penalty_rolls: list[int] = []  # subtracted: a cursed weapon's dice


class CreatureDied(Event):
    type: Literal["creature_died"] = "creature_died"
    target_id: str


class DistanceChanged(Event):
    """Who moved, and the creature that is now in reach or at a distance (8.1)."""

    type: Literal["distance_changed"] = "distance_changed"
    target_id: str
    in_reach: bool


class CreatureFled(Event):
    """It leaves the adventure, and what it carried stays behind."""

    type: Literal["creature_fled"] = "creature_fled"
    name: str
    item_ids: list[str] = []


class CreatureSurrendered(Event):
    """It stops fighting and lays down what it carried."""

    type: Literal["creature_surrendered"] = "creature_surrendered"
    item_ids: list[str] = []


class CreatureDrawn(Event):
    """A party member draws a creature off the one it was fighting."""

    type: Literal["creature_drawn"] = "creature_drawn"
    target_id: str


class CharacterDefeated(Event):
    type: Literal["character_defeated"] = "character_defeated"
    target_id: str


class GuardianRescued(Event):
    """At 0 hit points the adventure's guardian restores the hero to full (M7)."""

    type: Literal["guardian_rescued"] = "guardian_rescued"
    target_id: str
    guardian: str


class InitiativeRoll(BaseModel):
    model_config = ConfigDict(frozen=True)

    combatant_id: str
    d20: int
    bonus: int
    total: int
    d20_rolls: list[int] = []  # two when the party was surprised


class CombatStarted(Event):
    type: Literal["combat_started"] = "combat_started"
    initiative: list[InitiativeRoll]
    turn_order: list[str]
    at_a_distance: list[str] = []
    ambushers: list[str] = []  # the party did not see them coming


class TurnStarted(Event):
    """actor_id is the combatant whose turn it now is."""

    type: Literal["turn_started"] = "turn_started"
    turn_index: int
    combat_round: int


class CombatEnded(Event):
    type: Literal["combat_ended"] = "combat_ended"
    reason: Literal["hostiles_defeated", "party_defeated", "party_left"]


class AdventureLost(Event):
    type: Literal["adventure_lost"] = "adventure_lost"
    reason: str


class MovedTo(Event):
    type: Literal["moved_to"] = "moved_to"
    location_id: str


class LocationDiscovered(Event):
    type: Literal["location_discovered"] = "location_discovered"
    location_id: str


class DoorUnlocked(Event):
    type: Literal["door_unlocked"] = "door_unlocked"
    exit_id: str
    method: Literal["key", "picked", "forced", "mechanism"]
    # The same door seen from the other room: opened with it.
    other_side: str | None = None


class ItemTaken(Event):
    type: Literal["item_taken"] = "item_taken"
    item_id: str
    weapon: Weapon | None = None  # a found weapon joins the weapons, not the pack


class WeaponWielded(Event):
    type: Literal["weapon_wielded"] = "weapon_wielded"
    weapon_id: str
    name: str


class HiddenFound(Event):
    """A hidden item or exit is found: by passive Perception on entering, or by a search."""

    type: Literal["hidden_found"] = "hidden_found"
    target_id: str
    method: Literal["passive", "search"]


class CoinsTaken(Event):
    """Money picked up: its coins go into the purse, the item is gone."""

    type: Literal["coins_taken"] = "coins_taken"
    item_id: str
    name: str
    coins: Coins


class CoinsSpent(Event):
    type: Literal["coins_spent"] = "coins_spent"
    coins: Coins


class BodySearched(Event):
    """A dead creature is searched; what it carried now lies in its location."""

    type: Literal["body_searched"] = "body_searched"
    target_id: str
    item_ids: list[str]


class Healed(Event):
    type: Literal["healed"] = "healed"
    target_id: str
    rolls: list[int]
    modifier: int
    amount: int  # what was actually regained: never past maximum hit points


class ItemUsed(Event):
    type: Literal["item_used"] = "item_used"
    item_id: str
    name: str  # for the narrator: a used-up item is no longer in the scene
    used_up: bool


class HazardSprung(Event):
    """A trap or hazard goes off; the saving throws and damage follow as events."""

    type: Literal["hazard_sprung"] = "hazard_sprung"
    hazard_id: str
    name: str  # for the narrator: an unnoticed hazard is not in the scene


class ConditionGained(Event):
    """A party member gains a condition (M8.5: disadvantage on the next roll)."""

    type: Literal["condition_gained"] = "condition_gained"
    target_id: str
    condition: str
    source: str  # what gave it, for the narrator: a hazard's name


class ChallengeFailed(Event):
    """An attempt at a challenge failed; later attempts take its retry DC (M8.5)."""

    type: Literal["challenge_failed"] = "challenge_failed"
    challenge_id: str


class UnforeseenTried(Event):
    """An approach the book did not foresee was tried at a challenge that asks no
    roll (M8.6): one per challenge, whatever the roll gives."""

    type: Literal["unforeseen_tried"] = "unforeseen_tried"
    challenge_id: str


class QuestFlagSet(Event):
    type: Literal["quest_flag_set"] = "quest_flag_set"
    flag: str


class AttitudeChanged(Event):
    type: Literal["attitude_changed"] = "attitude_changed"
    target_id: str
    attitude: Attitude


class CreatureNamed(Event):
    """A stranger said its name: from now on it goes by that."""

    type: Literal["creature_named"] = "creature_named"
    target_id: str
    name: str


class AdventureWon(Event):
    type: Literal["adventure_won"] = "adventure_won"


def event_types() -> dict[str, type[Event]]:
    """Every event class by its type tag, read from the classes themselves so a new
    event needs no second list to be stored and read back."""
    return {cls.model_fields["type"].default: cls for cls in Event.__subclasses__()}


def event_from_stored(event_type: str, payload: dict) -> Event:
    return event_types()[event_type].model_validate(payload)
