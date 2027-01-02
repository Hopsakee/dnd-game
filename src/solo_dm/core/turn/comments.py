"""Spoiler-free comments (Jelle, PR #34, 2027-01-02): while playing he says that a
text belongs in another category than the converter gave it. Only texts he has
read are offered, so choosing one gives nothing away."""

from pydantic import BaseModel, ConfigDict

from solo_dm.core.adventure.schema import Adventure
from solo_dm.core.adventure.telling import AdventureText, Kind, ToldAs, texts_at
from solo_dm.core.state.models import GameState
from solo_dm.core.turn.scene import SceneContext, build_scene, earned_texts


class ShownText(BaseModel):
    model_config = ConfigDict(frozen=True)

    told_as: ToldAs
    at: str
    source: str
    text: str


class TextComment(ShownText):
    should_be: Kind
    turn_number: int
    note: str = ""


def shown_texts(state: GameState, adventure: Adventure, narration: str | None
                ) -> list[ShownText]:
    """The last narration, what is to be read here, and every text earned so far."""
    scene = build_scene(state, adventure)
    earned = earned_texts(state, adventure, everywhere=True)
    parts = _parts_read(state, adventure, scene)

    def read(t: AdventureText) -> bool:
        match t.part:
            case "reveals":
                return t.text in earned
            case "senses":
                return t.text in [n.senses for n in scene.nearby]
            case "activity":  # gone once it fights: whether he read it is not kept
                return (t.source, t.text) in [(c.creature_id, c.activity)
                                              for c in scene.creatures]
        return (t.source, t.part) in parts

    shown = [ShownText(told_as=t.kind, at=t.at, source=t.source, text=t.text.strip())
             for loc in adventure.locations for t in texts_at(adventure, loc.id)
             if t.text.strip() and read(t)]
    if narration:
        shown.insert(0, ShownText(told_as="narrated", at=scene.location_id,
                                  source="narrator", text=narration.strip()))
    return list(dict.fromkeys(shown))


def _parts_read(state: GameState, adventure: Adventure, scene: SceneContext
                ) -> set[tuple[str, str]]:
    """(id, part) of every name and description that has been on the screen. An item
    that lies there shows its name; its description is read in the pack."""
    still_there = {*state.items_on_floor, *state.items_carried}
    taken = [i for i in adventure.items if i.id not in still_there]  # used up ones too
    names = {scene.location_id, *state.sprung_hazards, *(h.hazard_id for h in scene.hazards),
             *(c.creature_id for c in scene.creatures), *(i.item_id for i in scene.items),
             *(i.id for i in taken)}
    described = {scene.location_id, *(i.id for i in taken if not (i.coins or i.weapon))}
    return {(i, "name") for i in names} | {(i, "description") for i in described}
