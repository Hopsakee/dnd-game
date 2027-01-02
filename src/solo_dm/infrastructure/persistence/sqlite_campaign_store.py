"""Campaigns in one SQLite file (plan 4.2). Each turn is written in a single
transaction: the turn row, its events and the snapshot after it. A rewind marks
later turns superseded and never deletes them."""

import json
from datetime import datetime
from pathlib import Path

from sqlite_utils import Database

from solo_dm.core.adventure.schema import Adventure
from solo_dm.core.ports import CampaignStorePort, CampaignSummary
from solo_dm.core.state.events import event_from_stored
from solo_dm.core.state.models import GameState
from solo_dm.core.turn.comments import TextComment
from solo_dm.core.turn.intent import Intent
from solo_dm.core.turn.session import StoredCampaign, TurnRecord

SCHEMA = """
create table if not exists campaigns (
    campaign_id integer primary key,
    adventure_id text not null,
    title text not null,
    created_at text not null,
    adventure_copy text not null,     -- frozen adventure JSON
    initial_state text not null,      -- turn-0 state JSON, incl. the party; replay starts here
    opening text,                     -- how the storyteller set the scene, before turn 1
    removed_at text                   -- taken off the list by the player; null while it is on it
);
create table if not exists players (
    campaign_id integer not null references campaigns,
    player_id text not null,
    display_name text not null,
    primary key (campaign_id, player_id)
);
create table if not exists turns (
    turn_id integer primary key,
    campaign_id integer not null references campaigns,
    turn_number integer not null,
    created_at text not null,
    actor_id text not null,
    player_id text not null,
    player_input text not null,
    intent text,                      -- intent JSON; null when none was valid
    validation_error text,
    fallback integer not null,
    compound integer not null,
    narration text not null,
    flag_note text,
    superseded_at text                -- set by a rewind; null while the turn is in play
);
create table if not exists events (
    turn_id integer not null references turns,
    sequence integer not null,
    event_type text not null,
    actor_id text,
    payload text not null,
    primary key (turn_id, sequence)
);
create table if not exists snapshots (
    turn_id integer primary key references turns,
    state text not null
);
create table if not exists comments (
    comment_id integer primary key,
    campaign_id integer not null references campaigns,
    created_at text not null,
    turn_number integer not null,
    told_as text not null,
    should_be text not null,
    at text not null,                 -- the place where it is told
    source text not null,             -- id of the place, creature, item or challenge
    text text not null,
    note text not null
);
"""


class UnknownCampaign(ValueError):
    pass


class LoggedTurn(TurnRecord):
    """A turn as logged, including turns a rewind superseded."""

    superseded: bool


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class SQLiteCampaignStore(CampaignStorePort):
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = Database(path)
        self._db.execute("pragma foreign_keys = on")
        self._db.executescript(SCHEMA)
        # A database from before 2027-01-02.
        self._db.table("campaigns").add_missing_columns([{"opening": "", "removed_at": ""}])

    def create(self, adventure: Adventure, initial_state: GameState) -> int:
        with self._db.atomic():
            campaign_id = self._db.table("campaigns").insert({
                "adventure_id": adventure.id,
                "title": adventure.title,
                "created_at": _now(),
                "adventure_copy": adventure.model_dump_json(),
                "initial_state": initial_state.model_dump_json(),
            }).last_pk
            players = {m.player_id for m in initial_state.party.values()}
            self._db.table("players").insert_all(
                {"campaign_id": campaign_id, "player_id": p, "display_name": p}
                for p in sorted(players))
        return campaign_id

    def record_turn(self, campaign_id: int, turn: TurnRecord, state: GameState) -> None:
        with self._db.atomic():
            turn_id = self._db.table("turns").insert({
                "campaign_id": campaign_id,
                "created_at": _now(),
                "intent": turn.intent.model_dump_json() if turn.intent else None,
                **turn.model_dump(exclude={"intent", "events"}),
            }).last_pk
            self._db.table("events").insert_all(
                {"turn_id": turn_id, "sequence": seq, "event_type": e.type,
                 "actor_id": e.actor_id, "payload": e.model_dump_json()}
                for seq, e in enumerate(turn.events))
            self._db.table("snapshots").insert(
                {"turn_id": turn_id, "state": state.model_dump_json()})

    def set_opening(self, campaign_id: int, opening: str) -> None:
        self._db.table("campaigns").update(campaign_id, {"opening": opening})

    def remove(self, campaign_id: int) -> None:
        self._campaign_row(campaign_id)
        self._db.table("campaigns").update(campaign_id, {"removed_at": _now()})

    def flag_turn(self, campaign_id: int, turn_number: int, note: str) -> None:
        with self._db.atomic():
            self._db.execute(
                "update turns set flag_note = ? where campaign_id = ? and turn_number = ?"
                " and superseded_at is null",
                (note, campaign_id, turn_number),
            )

    def add_comment(self, campaign_id: int, comment: TextComment) -> None:
        with self._db.atomic():
            self._db.table("comments").insert({
                "campaign_id": campaign_id, "created_at": _now(), **comment.model_dump()})

    def comments(self, adventure_id: str | None = None) -> list[dict]:
        """Every spoiler-free comment, oldest first, with its adventure."""
        return list(self._db.query(
            "select adventure_id, comments.* from comments join campaigns using (campaign_id)"
            " where :adventure is null or adventure_id = :adventure order by comment_id",
            {"adventure": adventure_id}))

    def load(self, campaign_id: int) -> StoredCampaign:
        campaign = self._campaign_row(campaign_id)
        rows = list(self._db.table("turns").rows_where(
            "campaign_id = ? and superseded_at is null", [campaign_id], order_by="turn_number"))
        initial = GameState.model_validate_json(campaign["initial_state"])
        state = initial
        if rows:
            snapshot = self._db.table("snapshots").get(rows[-1]["turn_id"])
            state = GameState.model_validate_json(snapshot["state"])
        return StoredCampaign(
            campaign_id=campaign_id,
            adventure=Adventure.model_validate(_upgraded(json.loads(campaign["adventure_copy"]))),
            initial_state=initial,
            turns=[self._turn(row) for row in rows],
            state=state,
            opening=campaign["opening"],
        )

    def list_campaigns(self) -> list[CampaignSummary]:
        rows = self._db.query(
            """
            select c.campaign_id, c.adventure_id, c.title, c.created_at,
                   count(t.turn_id) as turns,
                   coalesce((select json_extract(s.state, '$.outcome') from snapshots s
                             join turns lt on lt.turn_id = s.turn_id
                             where lt.campaign_id = c.campaign_id
                               and lt.superseded_at is null
                             order by lt.turn_number desc limit 1),
                            json_extract(c.initial_state, '$.outcome')) as outcome
            from campaigns c
            left join turns t on t.campaign_id = c.campaign_id and t.superseded_at is null
            where c.removed_at is null
            group by c.campaign_id order by c.campaign_id
            """
        )
        return [CampaignSummary(**row) for row in rows]

    def rewind(self, campaign_id: int, to_turn: int) -> None:
        self._campaign_row(campaign_id)
        with self._db.atomic():
            self._db.execute(
                "update turns set superseded_at = ? where campaign_id = ? and turn_number > ?"
                " and superseded_at is null",
                (_now(), campaign_id, to_turn),
            )

    def turn_log(
        self, campaign_id: int, fallback_only: bool = False, rejected_only: bool = False
    ) -> list[LoggedTurn]:
        """Every turn ever played in the campaign, superseded ones included, in the
        order played. fallback_only: ability-check fallback turns (plan 3.7), the
        mechanics worth building next. rejected_only: turns whose intent failed
        validation twice."""
        self._campaign_row(campaign_id)
        where = ["campaign_id = ?"]
        if fallback_only:
            where.append("fallback = 1")
        if rejected_only:
            where.append("validation_error is not null")
        rows = self._db.table("turns").rows_where(
            " and ".join(where), [campaign_id], order_by="turn_id")
        return [LoggedTurn(**dict(self._turn(row)), superseded=row["superseded_at"] is not None)
                for row in rows]

    def _campaign_row(self, campaign_id: int) -> dict:
        row = next(self._db.table("campaigns").rows_where(
            "campaign_id = ? and removed_at is null", [campaign_id]), None)
        if row is None:
            raise UnknownCampaign(
                f"No campaign {campaign_id}. List them with: solo-dm campaigns")
        return row

    def _turn(self, row: dict) -> TurnRecord:
        events = [
            event_from_stored(e["event_type"], json.loads(e["payload"]))
            for e in self._db.table("events").rows_where(
                "turn_id = ?", [row["turn_id"]], order_by="sequence")
        ]
        return TurnRecord(
            turn_number=row["turn_number"],
            actor_id=row["actor_id"],
            player_id=row["player_id"],
            player_input=row["player_input"],
            intent=Intent.model_validate_json(row["intent"]) if row["intent"] else None,
            validation_error=row["validation_error"],
            events=events,
            narration=row["narration"],
            fallback=bool(row["fallback"]),
            compound=bool(row["compound"]),
            flag_note=row["flag_note"],
        )


def _upgraded(adventure: dict) -> dict:
    """A frozen adventure copy in today's format. Copies made before every check
    needed an id and a goal (2026-11-14) get both, so old campaigns resume, and
    their checks become challenges any attempt can reach."""
    places = [*adventure.get("locations", []), *adventure.get("entities", [])]
    for place in places:
        for n, check in enumerate(place.get("checks", []), 1):
            skill = f" ({check['skill']})" if check.get("skill") else ""
            check.setdefault("id", f"{place['id']}_check_{n}")
            check.setdefault("goal", f"what the adventure lets you try here with "
                                     f"{check['ability']}{skill}")
    return adventure

