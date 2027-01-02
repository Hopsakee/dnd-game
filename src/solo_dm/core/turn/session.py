"""The turn pipeline (plan 3.5): interpret -> validate -> resolve -> apply ->
narrate, with a turn log. With a campaign store, every turn is stored as it is
played (plan 3.5 step 7, 9), so a campaign can be resumed and rewound."""

from pydantic import BaseModel, ValidationError

from solo_dm.core.adventure.schema import Adventure
from solo_dm.core.adventure.telling import Kind
from solo_dm.core.ports import CampaignStorePort, DicePort, LLMPort, LorePort
from solo_dm.core.state.apply import apply_events
from solo_dm.core.state.events import Event
from solo_dm.core.state.models import GameState
from solo_dm.core.turn.comments import ShownText, TextComment, shown_texts
from solo_dm.core.turn.intent import Intent
from solo_dm.core.turn.outcome import earned_now, tell
from solo_dm.core.turn.player_view import listed, place_actions, the
from solo_dm.core.turn.resolve import resolve_intent
from solo_dm.core.turn.scene import (
    NarratorScene,
    SceneContext,
    SceneTurn,
    build_scene,
    earned_texts,
    scene_tags,
)

# Next-door smells and sounds go to the narrator only on turns about perceiving;
# otherwise it repeats them every turn (play-test flag 8, 2026-11-13).
SENSING_ACTIONS = {"move", "look", "search"}
RECENT_TURNS = 3  # earlier turns the models see, for continuity

COMPOUND_NOTE = "(Only the first action was done.)"
NO_RULE_HINT = "so nothing happened. Try saying it another way."


class TurnRecord(BaseModel):
    turn_number: int
    actor_id: str
    player_id: str
    player_input: str
    intent: Intent | None
    validation_error: str | None
    events: list[Event]
    narration: str
    fallback: bool = False
    compound: bool = False
    flag_note: str | None = None


class StoredCampaign(BaseModel):
    """A campaign as read back: the frozen adventure copy, the turn-0 state, the
    turns still in play (not superseded by a rewind) and the latest snapshot."""

    campaign_id: int
    adventure: Adventure
    initial_state: GameState
    turns: list[TurnRecord]
    state: GameState
    opening: str | None = None  # None: a campaign from before 2027-01-02


class GameSession:
    def __init__(
        self,
        adventure: Adventure,
        state: GameState,
        llm: LLMPort,
        dice: DicePort,
        store: CampaignStorePort | None = None,
        campaign_id: int | None = None,
        turns: list[TurnRecord] | None = None,
        lore: LorePort | None = None,
        opening: str | None = None,
    ) -> None:
        self.adventure = adventure
        self.state = state
        self._llm = llm
        self._dice = dice
        self._store = store
        self.campaign_id = campaign_id
        self.turns: list[TurnRecord] = list(turns or [])
        self._lore = lore
        self.opening = opening  # the start of the story, before the first turn

    @classmethod
    def start_campaign(cls, store: CampaignStorePort, adventure: Adventure, state: GameState,
                       llm: LLMPort, dice: DicePort,
                       lore: LorePort | None = None) -> "GameSession":
        return cls(adventure, state, llm, dice, store, store.create(adventure, state),
                   lore=lore)

    @classmethod
    def resume(cls, store: CampaignStorePort, campaign_id: int, llm: LLMPort,
               dice: DicePort, lore: LorePort | None = None) -> "GameSession":
        stored = store.load(campaign_id)
        return cls(stored.adventure, stored.state, llm, dice, store, campaign_id, stored.turns,
                   lore, stored.opening)

    def tell_opening(self) -> str:
        """The storyteller sets the scene, once, before the first turn."""
        if self.opening is None:
            scene = self.scene()
            outcome = tell(next(iter(self.state.party)), Intent(action="look"), [], scene,
                           self.adventure, opening=True)
            self.opening = self._llm.narrate(outcome, scene.for_narrator())
            if self._store is not None:
                self._store.set_opening(self.campaign_id, self.opening)
        return self.opening

    def scene(self, state: GameState | None = None) -> SceneContext:
        scene = build_scene(state or self.state, self.adventure)
        recent = [SceneTurn(player_input=t.player_input, narration=t.narration)
                  for t in self.turns[-RECENT_TURNS:]]
        if self.opening is not None:
            recent.insert(0, SceneTurn(player_input="", narration=self.opening))
        scene = scene.model_copy(update={"recent": recent[-RECENT_TURNS:]})
        if self._lore is None:
            return scene
        return scene.model_copy(
            update={"lore": self._lore.search(tags=scene_tags(scene, self.adventure))})

    def play_turn(self, actor_id: str, player_input: str) -> TurnRecord:
        scene = self.scene()
        intent, error = self._interpret(player_input, scene)
        if intent is None or intent.action == "other":
            # Not an action in the game: ask what they want, from the scene.
            return self._record(actor_id, player_input, intent, error, [],
                                clarifying_question(scene))
        if intent.confidence == "low":
            question = f"Do you mean to {describe_intent(intent, scene)}, or something else?"
            return self._record(actor_id, player_input, intent, None, [], question)

        resolution = resolve_intent(self.state, self.adventure, actor_id, intent, self._dice)
        if resolution.rule_missing:
            # Said plainly: the narrator would turn it into "you cannot" in the fiction.
            narration = f"{resolution.blocked.rstrip('.')}, {NO_RULE_HINT}"
            return self._record(actor_id, player_input, intent, None, [], narration)
        before = self.state
        self.state = apply_events(before, resolution.events)
        outcome = tell(actor_id, intent, resolution.events, scene, self.adventure,
                       blocked=resolution.blocked, player_input=player_input)
        narration = self._llm.narrate(
            outcome, self._narration_scene(intent, before, resolution.events, outcome.arrived))
        if intent.compound:
            narration = f"{narration} {COMPOUND_NOTE}"
        return self._record(actor_id, player_input, intent, None, resolution.events, narration)

    def earned_in(self, record: TurnRecord) -> list[str]:
        """The texts a turn earned, which the screens show word for word (M8.6)."""
        return earned_now(record.events, self.adventure)

    def _narration_scene(self, intent: Intent, before: GameState, events: list[Event],
                         arrived: bool) -> NarratorScene:
        """The scene after the turn, without goals; plus lore the interpreter asked
        for (plan 3.8), and what the party has learnt here, or everywhere when the
        player asks what they know. A text earned this turn the game prints itself, so
        for the narrator it is not earned yet, nor is anything that comes with it: the
        teller's name, the item that is now on offer."""
        untold = apply_events(before, [
            e for e in events if e.type != "creature_named"
            and not (e.type == "quest_flag_set" and self.adventure.reveals(e.flag))])
        scene = self.scene(untold).for_narrator(
            earned_texts(untold, self.adventure, everywhere=bool(intent.lore_query)),
            speaks_to=intent.target_id)
        if intent.action not in SENSING_ACTIONS and not arrived:
            scene = scene.model_copy(update={"nearby": []})
        if self._lore is None or not intent.lore_query:
            return scene
        extra = [s for s in self._lore.search(intent.lore_query) if s not in scene.lore]
        return scene.model_copy(update={"lore": scene.lore + extra})

    def flag_last_turn(self, note: str) -> None:
        note = note or "wrong"  # a flag without words is still a flag
        last = self.turns[-1]
        self.turns[-1] = last.model_copy(update={"flag_note": note})
        if self._store is not None:
            self._store.flag_turn(self.campaign_id, last.turn_number, note)

    def shown_texts(self) -> list[ShownText]:
        """What the player can comment on: only what he has read."""
        last = self.turns[-1].narration if self.turns else self.opening
        return shown_texts(self.state, self.adventure, last)

    def comment_on(self, text: ShownText, should_be: Kind, note: str = "") -> None:
        """Keeps that a text belongs in another category, for the converter."""
        if self._store is not None:
            self._store.add_comment(self.campaign_id, TextComment(
                **text.model_dump(), should_be=should_be, note=note,
                turn_number=len(self.turns)))

    def _interpret(self, player_input: str, scene: SceneContext):
        error = None
        for _ in range(2):  # one retry with the validation error
            raw = self._llm.interpret(player_input, scene, error)
            try:
                intent = Intent.model_validate(raw)
            except ValidationError as invalid:
                error = str(invalid)
                continue
            known = scene.valid_ids()
            unknown = [i for i in (intent.target_id, intent.item_id) if i and i not in known]
            if not unknown:
                return intent, None
            error = f"unknown ids {unknown}; choose from {sorted(known)}"
        return None, error

    def _record(self, actor_id, player_input, intent, error, events, narration) -> TurnRecord:
        record = TurnRecord(
            turn_number=len(self.turns) + 1,
            actor_id=actor_id,
            player_id=self.state.party[actor_id].player_id,
            player_input=player_input,
            intent=intent,
            validation_error=error,
            events=events,
            narration=narration,
            compound=bool(intent and intent.compound),
            fallback=bool(intent and intent.action == "ability_check"),
        )
        self.turns.append(record)
        if self._store is not None:
            self._store.record_turn(self.campaign_id, record, self.state)
        return record


def describe_intent(intent: Intent, scene: SceneContext) -> str:
    """An intent in plain words, from the scene's names, to ask back with."""
    names = {e.exit_id: f"the way {e.direction}" for e in scene.exits}
    names |= {c.creature_id: c.in_a_sentence for c in scene.creatures}
    names |= {i.item_id: the(i.name) for i in scene.items}
    names |= {i.item_id: the(i.name) for m in scene.party for i in m.inventory}
    names |= {w.weapon_id: the(w.name) for m in scene.party for w in m.weapons}
    target = names.get(scene.without_goal(intent.target_id or intent.item_id) or "", "")
    exit_ = next((e for e in scene.exits if e.exit_id == intent.target_id), None)
    if intent.action == "ability_check":
        how = (intent.skill or intent.ability or "an ability").replace("_", " ")
        return f"try it with {how}" + (f" on {target}" if target else "")
    verb = {
        "move": f"go {exit_.direction}" if exit_ else "go somewhere",
        "attack": "attack", "taunt": "taunt", "take": "take", "use_item": "use", "open": "open",
        "unlock": "unlock", "talk": "talk to", "look": "look around", "search": "search",
        "examine": "examine", "wield": "wield",
    }[intent.action]
    if intent.action in ("move", "look"):
        return verb
    if not target:
        target = {"search": "the room", "talk": "someone", "examine": "something"}.get(
            intent.action, "")
    return f"{verb} {target}".strip()


def clarifying_question(scene: SceneContext) -> str:
    """Asked after the retry also failed (plan 3.5 step 3): what can be done here,
    built from the scene so it needs no model call and names nothing hidden."""
    options = listed(place_actions(scene) or ["look around"], "or")
    return f"I did not understand that. Do you want to {options}, or something else?"
