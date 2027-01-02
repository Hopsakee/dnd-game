"""What the player's screens show, shared by the terminal and the web app:
shortcut expansion, a place in prose, what can be done there, and the map of
discovered rooms. Built from state, so it never names a room or a hidden exit the
party has not found."""

from collections import Counter
from collections.abc import Iterable, Mapping

from pydantic import BaseModel

from solo_dm.core.adventure.map_schema import AdventureMap
from solo_dm.core.adventure.schema import Adventure
from solo_dm.core.state.models import GameState
from solo_dm.core.turn.scene import PerceivedScene

# Typed often, so short (play-test flag 10, 2026-11-13). Only the first word is
# expanded: "a goblin" is "attack goblin".
SHORTCUTS = {"a": "attack", "n": "go north", "s": "go south", "e": "go east", "w": "go west"}


def expand_shortcut(line: str) -> str:
    first, _, rest = line.partition(" ")
    if first.lower() not in SHORTCUTS:
        return line
    return f"{SHORTCUTS[first.lower()]} {rest}".strip()


def place_actions(scene: PerceivedScene) -> dict[str, str]:
    """What this place offers: each line the player could type, and its label. The
    story may leave out a way, a person or an item; this does not (Jelle, 2027-01-02)."""
    actions = {}
    for e in scene.exits:
        line = f"force {e.direction}" if e.stuck else f"go {e.direction}"
        known = [note for note in (e.leads_to, "locked" if e.locked else None) if note]
        actions[line] = f"{line} ({', '.join(known)})" if known else line
    lines = []
    for c in scene.creatures:
        lines.append(f"search {c.name}" if not c.alive else
                     f"attack {c.name}" if c.attitude == "hostile" else
                     f"talk to {c.in_a_sentence}")
    lines += [f"take {i.name}" for i in scene.items]
    return actions | {line: line for line in lines}


def quick_actions(scene: PerceivedScene) -> dict[str, str]:
    """What the place offers, and what the party can do with what it carries."""
    lines = [f"use {i.name}" for m in scene.party for i in m.inventory]
    lines += [f"wield {w.name}" for m in scene.party for w in m.weapons if not w.wielded]
    return place_actions(scene) | {line: line for line in lines}


def place_in_prose(scene: PerceivedScene) -> str:
    """The place as it is now, without the storyteller: for `look`, which is free, and
    for when the model does not answer. Names what is here, never a list."""
    told = [" ".join(scene.description.split())]
    alike: Counter[tuple] = Counter()  # two goblins are told as two goblins
    for c in scene.creatures:
        who = c.name if c.named else _a(c.name.lower())
        if c.activity:
            told.append(f"{who} {c.activity}.")
            continue
        doing = (("lies dead", "lie dead") if not c.alive else
                 ("keeps its distance", "keep their distance") if c.at_a_distance else
                 ("is here", "are here"))
        alike[who, c.name.lower(), doing] += 1
    for (who, name, (one, many)), count in alike.items():
        told.append(f"{who} {one}." if count == 1 else
                    f"{NUMBERS.get(count, count)} {_plural(name)} {many}.")
    if scene.items:
        told.append(f"You see {listed(the(i.name) for i in scene.items)}.")
    if scene.hazards:
        told.append(f"You have noticed {listed(the(h.name) for h in scene.hazards)}, "
                    "and keep clear.")
    told += [f"From the way {n.direction} you notice {n.senses}." for n in scene.nearby]
    return " ".join(told)


NUMBERS = {2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six"}


def _a(name: str) -> str:
    return f"{'An' if name[0] in 'aeiou' else 'A'} {name}"


def the(name: str) -> str:
    """'the Iron Key', but "Osk's Lamp"."""
    return name if "'s " in name else f"the {name}"


def _plural(name: str) -> str:
    if name.endswith("f"):
        return f"{name[:-1]}ves"
    return f"{name}es" if name.endswith(("s", "x", "ch", "sh")) else f"{name}s"


def listed(names: Iterable[str], word: str = "and") -> str:
    *first, last = names
    return f"{', '.join(first)} {word} {last}" if first else last


class MapRoom(BaseModel):
    location_id: str
    name: str
    current: bool


class MapLink(BaseModel):
    from_id: str
    to_id: str
    direction: str
    door: bool = False
    shut: bool = False  # locked, stuck or sealed: not passable yet


class KnownMap(BaseModel):
    rooms: list[MapRoom]  # in the order they were discovered
    links: list[MapLink]  # one per known exit, so a two-way passage appears twice


def known_map(state: GameState, adventure: Adventure) -> KnownMap:
    rooms, links = [], []
    for location_id in state.discovered_locations:
        location = adventure.location(location_id)
        rooms.append(MapRoom(location_id=location_id, name=location.name,
                             current=location_id == state.party_location))
        links += [MapLink(from_id=location_id, to_id=e.to, direction=e.direction, door=e.door,
                          shut=e.id in state.locked_exits)
                  for e in location.exits
                  if e.to in state.discovered_locations and e.id not in state.hidden_unfound]
    return KnownMap(rooms=rooms, links=links)


Rect = tuple[int, int, int, int]  # x, y, width, height in image pixels


class RevealedMap(BaseModel):
    seen: list[Rect]  # discovered locations and the openings out of them
    here: list[Rect]  # the party's location; empty off the map
    view: Rect  # what is seen, with a cell of margin


def revealed_map(state: GameState, adventure_map: AdventureMap,
                 within: Mapping[str, str] | None = None) -> RevealedMap | None:
    """The parts of the book's player map the party has seen, or None when the
    adventure has none or nothing on it is discovered yet (Azzinax flag 22).
    `within`: a place inside a room (M8.5) shows as that room."""
    within = within or {}
    if adventure_map.player_image is None or adventure_map.cell_px is None:
        return None
    size = adventure_map.cell_px

    def pixels(c0: int, r0: int, c1: int, r1: int) -> Rect:
        x, y = round(c0 * size), round(r0 * size)
        return x, y, round((c1 + 1) * size) - x, round((r1 + 1) * size) - y

    def cells_of(location_id: str) -> list[Rect]:
        location = adventure_map.locations.get(within.get(location_id, location_id))
        return [pixels(*cell) for cell in location.cells] if location else []

    seen: list[Rect] = []
    for location_id in state.discovered_locations:
        location_id = within.get(location_id, location_id)
        location = adventure_map.locations.get(location_id)
        if location is None:
            continue
        seen += cells_of(location_id)
        seen += [pixels(int(o.at[0] // size), int(o.at[1] // size),
                        int(o.at[0] // size), int(o.at[1] // size))
                 for o in location.openings if o.at is not None]
    seen = list(dict.fromkeys(seen))
    if not seen:
        return None
    x0 = max(0, min(x for x, _, _, _ in seen) - round(size))
    y0 = max(0, min(y for _, y, _, _ in seen) - round(size))
    x1 = max(x + w for x, _, w, _ in seen) + round(size)
    y1 = max(y + h for _, y, _, h in seen) + round(size)
    return RevealedMap(seen=seen, here=cells_of(state.party_location),
                       view=(x0, y0, x1 - x0, y1 - y0))
