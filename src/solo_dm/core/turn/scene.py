"""Scene context: only what the party can perceive (plan 3.5 step 1).
Undiscovered locations are named only by direction, and hidden items and exits
the party has not found, and what a creature carries, are left out, so neither
interpreter nor narrator can leak or target what the party has not seen."""

from typing import Any

from pydantic import BaseModel, Field

from solo_dm.core.adventure.schema import Adventure, Requires
from solo_dm.core.ports import LoreSnippet
from solo_dm.core.state.combatants import in_reach
from solo_dm.core.state.models import CreatureState, GameState
from solo_dm.core.turn.combat import active_combatant

GUARDIAN_ID = "guardian"  # the guardian's id in the scene, to talk to
COINS_ID = "coins"  # a party member's money, shown in the pack as one thing


class SceneExit(BaseModel):
    exit_id: str
    direction: str
    leads_to: str | None  # location name once discovered
    locked: bool
    stuck: bool = False  # closed but not locked: forced open, not unlocked (M7)
    door: bool = False  # for the models: a door, not an open way


class SceneCreature(BaseModel):
    creature_id: str
    name: str
    attitude: str
    alive: bool
    activity: str | None = None
    at_a_distance: bool = False  # in a fight: out of a sword's reach
    named: bool = Field(default=False, exclude=True)

    @property
    def in_a_sentence(self) -> str:
        """"the Goblin Warrior", but "Wenna": for the game's own sentences."""
        return self.name if self.named else f"the {self.name}"


class SceneItem(BaseModel):
    item_id: str
    name: str
    description: str | None = None

    @classmethod
    def of(cls, adventure: Adventure, item_id: str) -> "SceneItem":
        item = adventure.item(item_id)
        return cls(item_id=item_id, name=item.name, description=item.description)


class SceneWeapon(BaseModel):
    weapon_id: str
    name: str
    stats: str
    wielded: bool  # in hand: attacks use it


class ScenePartyMember(BaseModel):
    character_id: str
    name: str
    hp: int
    max_hp: int
    defeated: bool
    armor_class: int
    armor: str | None
    weapons: list[SceneWeapon]
    inventory: list[SceneItem]
    conditions: list[str] = []  # M8.5: disadvantage_on_next_roll


class SceneHazard(BaseModel):
    """A trap or hazard here that the party has noticed and so avoids."""

    hazard_id: str
    name: str


class SceneChallenge(BaseModel):
    """Something the book lets the party attempt here, until it succeeds."""

    challenge_id: str
    goal: str
    by: str | None = None  # the action that earns it without a roll (M8.6)
    creature_id: str | None = None  # set when the attempt is aimed at a creature


class SceneSense(BaseModel):
    direction: str  # the exit it comes through
    senses: str


class SceneCompanion(BaseModel):
    """Someone travelling with the party who is not a combatant (the guardian)."""

    companion_id: str
    name: str


class SceneTurn(BaseModel):
    """An earlier turn as the player saw it, for continuity."""

    player_input: str
    narration: str


class PerceivedScene(BaseModel):
    """What the party can perceive. Both models get every field here, so a field
    that can name something the player has not earned belongs in SceneContext."""

    location_id: str
    location_name: str
    description: str
    exits: list[SceneExit]
    nearby: list[SceneSense] = []
    hazards: list[SceneHazard] = []
    creatures: list[SceneCreature]
    companions: list[SceneCompanion] = []
    items: list[SceneItem]
    party: list[ScenePartyMember]
    in_combat: bool
    active_combatant: str | None
    # Background for the tagged location, creatures and items here, and for what
    # the interpreter asked to look up. Context only: it never changes outcomes.
    lore: list[LoreSnippet] = []
    # The last few turns (Azzinax play test, 2026-11-14), so the story keeps to
    # what it already said. Filled by the session; never changes outcomes.
    recent: list[SceneTurn] = []


class NarratorScene(PerceivedScene):
    """The narrator's scene: no goals, and the earned texts that belong here (M8.6)."""

    known: list[str] = []


class SceneContext(PerceivedScene):
    """The interpreter's scene: with the goals the player's words may aim at."""

    challenges: list[SceneChallenge] = []

    def for_narrator(self, known: list[str] | None = None, speaks_to: str | None = None
                     ) -> NarratorScene:
        """Of the companions only the one the player speaks to: nobody has introduced
        them, so the storyteller does not bring them up."""
        seen = {name: getattr(self, name) for name in PerceivedScene.model_fields}
        seen["companions"] = [c for c in self.companions if c.companion_id == speaks_to]
        return NarratorScene(**seen, known=known or [])

    def without_goal(self, target_id: str | None) -> str | None:
        """The target as the player may know it: a challenge's creature (or None)
        instead of the challenge, whose id can give its goal away."""
        creature_of = {c.challenge_id: c.creature_id for c in self.challenges}
        return creature_of.get(target_id, target_id)

    def valid_ids(self) -> set[str]:
        held = {i.item_id for m in self.party for i in m.inventory}
        held |= {w.weapon_id for m in self.party for w in m.weapons}
        return (
            {e.exit_id for e in self.exits}
            | {c.creature_id for c in self.creatures}
            | {i.item_id for i in self.items}
            | {c.challenge_id for c in self.challenges}
            | {c.companion_id for c in self.companions}
            | held
        )


def scene_tags(scene: SceneContext, adventure: Adventure) -> list[str]:
    """Tags of the location and of every creature and item the scene shows."""
    tags = list(adventure.location(scene.location_id).tags)
    for creature in scene.creatures:
        tags += adventure.entity(creature.creature_id).tags
    for item_id in [i.item_id for i in scene.items]:
        tags += adventure.item(item_id).tags
    return list(dict.fromkeys(tags))


def open_challenges(state: GameState, adventure: Adventure) -> list[tuple[str | None, Any]]:
    """(creature id or None, check) of every challenge the party can attempt
    here: the location's, and those of living creatures here, until done."""
    here = [(None, c) for c in adventure.location(state.party_location).checks]
    here += [(creature.creature_id, c)
             for creature in state.creatures.values()
             if creature.alive and creature.location == state.party_location
             for c in adventure.entity(creature.creature_id).checks]
    return [(who, c) for who, c in here if c.on_success.set_flag not in state.quest_flags
            and holds(state, c.requires)]


def earned_texts(state: GameState, adventure: Adventure, everywhere: bool = False) -> list[str]:
    """The texts the party has earned (M8.6), looked up by flag: those earned in
    this place or from a creature here, or all of them."""
    places = [(loc.id, loc.checks) for loc in adventure.locations]
    places += [(state.creatures[e.id].location, e.checks) for e in adventure.entities]
    return [c.on_success.reveals for place, checks in places for c in checks
            if c.on_success.reveals and c.on_success.set_flag in state.quest_flags
            and (everywhere or place == state.party_location)]


def holds(state: GameState, requires: Requires) -> bool:
    """Whether a requirement (M8.5) holds now."""
    defeated = {c.creature_id for c in state.creatures.values() if c.defeated}
    return requires.holds(state.quest_flags, defeated)


def build_scene(state: GameState, adventure: Adventure) -> SceneContext:
    location = adventure.location(state.party_location)
    return SceneContext(
        location_id=location.id,
        location_name=location.name,
        description=location.description,
        exits=[
            SceneExit(
                exit_id=e.id,
                direction=e.direction,
                leads_to=adventure.location(e.to).name
                if e.to in state.discovered_locations
                else None,
                locked=e.id in state.locked_exits and not _stuck(adventure, e.id),
                stuck=e.id in state.locked_exits and _stuck(adventure, e.id),
                door=e.door,
            )
            for e in location.exits
            if e.id not in state.hidden_unfound
        ],
        nearby=[
            SceneSense(direction=e.direction, senses=adventure.location(e.to).senses)
            for e in location.exits
            if e.id not in state.hidden_unfound and adventure.location(e.to).senses
        ],
        hazards=[
            SceneHazard(hazard_id=h.id, name=h.name)
            for h in location.hazards
            if h.hidden is not None and h.id not in state.hidden_unfound
            and h.id not in state.sprung_hazards
        ],
        challenges=[
            SceneChallenge(challenge_id=c.id, goal=c.goal, by=c.by, creature_id=creature_id)
            for creature_id, c in open_challenges(state, adventure)
        ],
        creatures=[
            SceneCreature(
                creature_id=c.creature_id, name=c.name, attitude=c.attitude, alive=c.alive,
                activity=_activity(c, adventure),
                at_a_distance=c.attitude == "hostile" and not in_reach(state, c.creature_id),
                named=c.named,
            )
            for c in state.creatures.values()
            if c.location == location.id
        ],
        companions=[SceneCompanion(companion_id=GUARDIAN_ID, name=state.guardian)]
        if state.guardian and state.rescues_left > 0 else [],
        items=[
            SceneItem.of(adventure, item_id)
            for item_id, where in state.items_on_floor.items()
            if where == location.id and item_id not in state.hidden_unfound
            and holds(state, adventure.item(item_id).requires)
        ],
        party=[
            ScenePartyMember(
                character_id=m.character_id,
                name=m.name,
                hp=m.hp,
                max_hp=m.max_hp,
                defeated=m.defeated,
                armor_class=m.armor_class,
                armor=m.armor,
                weapons=[SceneWeapon(weapon_id=w.weapon_id, name=w.name, stats=w.stats(),
                                     wielded=w == m.weapon_in_hand()) for w in m.weapons],
                inventory=[SceneItem.of(adventure, i) for i in m.inventory]
                + ([SceneItem(item_id=COINS_ID, name=f"Coins ({m.coins})")]
                   if m.coins.count() else []),
                conditions=list(m.conditions),
            )
            for m in state.party.values()
        ],
        in_combat=state.in_combat,
        active_combatant=active_combatant(state),
    )


def _activity(creature: CreatureState, adventure: Adventure) -> str | None:
    if not creature.alive or creature.attitude == "hostile":
        return None
    if creature.surrendered:
        return "has surrendered"
    return adventure.entity(creature.creature_id).activity


def _stuck(adventure: Adventure, exit_id: str) -> bool:
    lock = adventure.lock(exit_id)
    return lock is not None and lock.stuck
