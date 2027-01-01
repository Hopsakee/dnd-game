"""The interpreter's output (plan 3.6). The acting character is attached by
Python, never produced by the model."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from solo_dm.core.rules.rules_difficulty import TaskCategory
from solo_dm.core.state.models import Ability

Action = Literal[
    "move", "attack", "taunt", "take", "use_item", "open", "unlock", "talk", "ability_check",
    "look", "search", "examine", "wield", "other",
]


class Intent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Action
    target_id: str | None = None
    item_id: str | None = None
    ability: Ability | None = None
    skill: str | None = None
    approach: str = ""  # for the log; never shown to the narrator (plan 8.3)
    task_category: TaskCategory | None = None
    lore_query: str | None = None
    confidence: Literal["low", "medium", "high"] = "high"
    compound: bool = False  # the input held more actions; only the first is resolved
    # Another way to a goal than the one it names, which could plausibly win it (M8.6).
    unforeseen: bool = False

    @model_validator(mode="after")
    def _an_unforeseen_try_is_rolled(self) -> "Intent":
        if self.unforeseen and self.ability is None:
            raise ValueError("an unforeseen try is rolled: give its ability and task_category")
        return self
