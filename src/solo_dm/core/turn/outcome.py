"""What the narrator receives: the decided outcome of one turn, as a chosen list
of fields (plan 8.3). The intent and the events name things the player may not
have earned yet (a goal, a challenge id, a flag, a DC, the interpreter's own
words), so nothing reaches the narrator unless it is listed here."""

from collections.abc import Iterable, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict

from solo_dm.core.adventure.schema import Adventure
from solo_dm.core.state.events import Event
from solo_dm.core.turn.intent import Action, Intent
from solo_dm.core.turn.scene import SceneContext

ROLL = ("d20", "d20_rolls", "roll_mode", "modifier", "total", "success", "ends_condition")
# Per event type the fields the narrator gets, besides who did it. None: the
# event is not told at all. A new event must be added here (a test checks it).
TOLD: dict[str, tuple[str, ...] | None] = {
    "check_rolled": ("ability", "skill", *ROLL),
    "saving_throw_rolled": ("ability", *ROLL),
    "attack_rolled": ("target_id", "attack_name", "d20", "d20_rolls", "roll_mode",
                      "attack_bonus", "hit", "critical", "ends_condition", "opportunity"),
    "damage_dealt": ("target_id", "rolls", "modifier", "amount", "damage_type",
                     "penalty_rolls"),
    "creature_died": ("target_id",),
    "distance_changed": ("target_id", "in_reach"),
    "creature_fled": ("name", "item_ids"),
    "creature_surrendered": ("item_ids",),
    "creature_drawn": ("target_id",),
    "character_defeated": ("target_id",),
    "guardian_rescued": ("target_id", "guardian"),
    # The order is enough; no talk of rolls (flag 23).
    "combat_started": ("turn_order", "ambushers"),
    "turn_started": ("combat_round",),
    "combat_ended": ("reason",),
    "adventure_lost": ("reason",),
    "moved_to": ("location_id",),
    "location_discovered": ("location_id",),
    "door_unlocked": ("exit_id", "method"),
    "item_taken": ("item_id",),
    "weapon_wielded": ("weapon_id", "name"),
    "hidden_found": ("target_id", "method"),
    "coins_taken": ("item_id", "name", "coins"),
    "coins_spent": ("coins",),
    "body_searched": ("target_id", "item_ids"),
    "healed": ("target_id", "rolls", "modifier", "amount"),
    "item_used": ("item_id", "name", "used_up"),
    "hazard_sprung": ("hazard_id", "name"),
    "condition_gained": ("target_id", "condition", "source"),
    "challenge_failed": None,
    "unforeseen_tried": None,
    "creature_named": None,  # the earned text says it
    "quest_flag_set": (),  # that the attempt succeeded, never the flag's name
    "attitude_changed": ("target_id", "attitude"),
    "adventure_won": (),
}


class ToldEvent(BaseModel):
    """One event as the narrator gets it: its type and the fields in TOLD."""

    model_config = ConfigDict(frozen=True, extra="allow")

    type: str
    actor_id: str | None = None


class TurnOutcome(BaseModel):
    actor_id: str
    action: Action
    target_id: str | None = None  # never a challenge: its creature, if it has one
    item_id: str | None = None
    events: list[ToldEvent] = []
    blocked: str | None = None
    # The party came here this turn, or the story starts here: the narration is all
    # the player reads about the place (Jelle, 2027-01-02).
    arrived: bool = False
    # The player's own words, so a question in them gets answered; they never
    # change what happened (play-test flag 5, 2026-11-13).
    player_input: str = ""

    @property
    def is_opening(self) -> bool:
        return self.arrived and not self.events


def tell(actor_id: str, intent: Intent, events: Sequence[Event], scene: SceneContext,
         adventure: Adventure, blocked: str | None = None,
         player_input: str = "", opening: bool = False) -> TurnOutcome:
    """The outcome for the narrator. `scene` is the one the intent was read in."""
    return TurnOutcome(
        actor_id=actor_id, action=intent.action,
        target_id=scene.without_goal(intent.target_id), item_id=intent.item_id,
        events=[t for e in events if (t := told(e, adventure)) is not None],
        blocked=blocked, player_input=player_input,
        arrived=opening or any(e.type == "moved_to" for e in events),
    )


def told(event: Event, adventure: Adventure) -> ToldEvent | None:
    fields = TOLD[event.type]
    if fields is None:
        return None
    seen: dict[str, Any] = {name: getattr(event, name) for name in fields}
    if event.type == "quest_flag_set":
        # The game prints an earned text itself, after the narration. The narrator
        # hears that one follows, not what it says: given the text, it retold it
        # (live test on Haiku, 2027-01-01).
        seen["text_follows"] = adventure.reveals(event.flag) is not None
    return ToldEvent(type=event.type, actor_id=event.actor_id, **seen)


def earned_now(events: Iterable[Event], adventure: Adventure) -> list[str]:
    """The texts these events earn, for the player's screen (M8.6)."""
    flags = [e.flag for e in events if e.type == "quest_flag_set"]
    return [text for flag in flags if (text := adventure.reveals(flag)) is not None]
