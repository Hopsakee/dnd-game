"""Game state models. Frozen: state changes only through apply_event()."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

Ability = Literal["STR", "DEX", "CON", "INT", "WIS", "CHA"]


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True)


class AbilityScores(FrozenModel):
    STR: int
    DEX: int
    CON: int
    INT: int
    WIS: int
    CHA: int

    def modifier(self, ability: Ability) -> int:
        return (getattr(self, ability) - 10) // 2


DENOMINATIONS = ("pp", "gp", "sp", "cp")  # most valuable first
COPPER_VALUE = {"pp": 1000, "gp": 100, "sp": 10, "cp": 1}


class Coins(FrozenModel):
    """Money as amounts per denomination (after M7: Azzinax flags 18-19)."""

    pp: int = 0
    gp: int = 0
    sp: int = 0
    cp: int = 0

    def count(self) -> int:
        return sum(getattr(self, d) for d in DENOMINATIONS)

    def plus(self, other: "Coins") -> "Coins":
        return Coins(**{d: getattr(self, d) + getattr(other, d) for d in DENOMINATIONS})

    def minus(self, other: "Coins") -> "Coins":
        return Coins(**{d: getattr(self, d) - getattr(other, d) for d in DENOMINATIONS})

    def cheapest(self, number: int) -> "Coins":
        """The `number` least valuable coins in the purse: what paying a coin costs."""
        taken: dict[str, int] = {}
        for d in reversed(DENOMINATIONS):
            taken[d] = min(getattr(self, d), number - sum(taken.values()))
        return Coins(**taken)

    def __str__(self) -> str:
        return ", ".join(f"{getattr(self, d)} {d}" for d in DENOMINATIONS if getattr(self, d))


class Weapon(FrozenModel):
    weapon_id: str
    name: str
    ability: Ability
    damage_dice: str
    damage_type: str
    # Dice subtracted from every hit's damage (the Cursed Warhammer: 1d4).
    damage_penalty: str | None = None

    def stats(self) -> str:
        penalty = f", -{self.damage_penalty} damage" if self.damage_penalty else ""
        return f"{self.damage_dice} {self.damage_type}{penalty}"


class Character(FrozenModel):
    character_id: str
    name: str
    player_id: str
    level: int
    abilities: AbilityScores
    max_hp: int
    hp: int
    armor_class: int
    armor: str | None = None  # what is worn, for the narrator; armor_class does the rules
    proficiency_bonus: int
    skill_proficiencies: tuple[str, ...] = ()
    saving_throw_proficiencies: tuple[Ability, ...] = ()
    weapons: tuple[Weapon, ...] = ()
    wielded: str | None = None  # a weapon_id; None: the first weapon
    inventory: tuple[str, ...] = ()
    coins: Coins = Coins()
    conditions: tuple[str, ...] = ()
    defeated: bool = False

    def weapon_in_hand(self) -> Weapon | None:
        return next((w for w in self.weapons if w.weapon_id == self.wielded),
                    self.weapons[0] if self.weapons else None)


Attitude = Literal["hostile", "indifferent", "friendly"]


class AttackProfile(FrozenModel):
    name: str
    attack_bonus: int
    damage_dice: str
    damage_modifier: int
    damage_type: str
    damage_penalty: str | None = None  # dice subtracted from the damage


class CreatureState(FrozenModel):
    creature_id: str
    name: str
    srd_ref: str
    location: str
    attitude: Attitude
    armor_class: int
    max_hp: int
    hp: int
    initiative_bonus: int
    attacks: tuple[AttackProfile, ...]
    alive: bool = True
    named: bool = False  # name is their own (Wenna), not a kind (Goblin Warrior)

    def in_a_sentence(self) -> str:
        return self.name if self.named else f"the {self.name}"


class GameState(FrozenModel):
    """Whole-game state. The party is keyed by character_id: never assume one hero."""

    party: dict[str, Character]
    party_location: str
    creatures: dict[str, CreatureState] = {}
    turn_number: int = 0
    turn_order: tuple[str, ...] = ()
    active_turn_index: int = 0
    combat_round: int = 0
    in_combat: bool = False
    outcome: Literal["playing", "won", "lost"] = "playing"
    discovered_locations: tuple[str, ...] = ()
    items_on_floor: dict[str, str] = {}  # item_id -> location_id; held items are in inventory
    items_carried: dict[str, str] = {}  # item_id -> creature_id, until the body is searched
    hidden_unfound: tuple[str, ...] = ()  # ids of hidden items and exits not yet found
    locked_exits: tuple[str, ...] = ()
    sprung_hazards: tuple[str, ...] = ()
    guardian: str | None = None  # who rescues a hero at 0 HP, while rescues_left > 0
    rescues_left: int = 0
    quest_flags: tuple[str, ...] = ()
    failed_challenges: tuple[str, ...] = ()  # attempted and failed at least once (M8.5)
    # Challenges whose one try the book did not foresee is used (M8.6).
    unforeseen_tried: tuple[str, ...] = ()


class CreatureStatBlock(FrozenModel):
    """SRD reference data for a creature kind."""

    stat_block_id: str
    name: str
    armor_class: int
    hit_points: int
    initiative_bonus: int
    abilities: AbilityScores
    attacks: tuple[AttackProfile, ...]
    # "1/4", "2": what it is worth in an encounter's budget (adventure-ingest).
    challenge_rating: str | None = None
    scaled_from: str | None = None  # the book's stat block this one was cut down from
    not_implemented: tuple[str, ...] = ()


def creature_from_stat_block(
    block: CreatureStatBlock, creature_id: str, location: str, attitude: Attitude,
    name: str | None = None,
) -> CreatureState:
    return CreatureState(
        creature_id=creature_id,
        name=name or block.name,
        named=name is not None,
        srd_ref=block.stat_block_id,
        location=location,
        attitude=attitude,
        armor_class=block.armor_class,
        max_hp=block.hit_points,
        hp=block.hit_points,
        initiative_bonus=block.initiative_bonus,
        attacks=block.attacks,
    )
