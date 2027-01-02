# Build Plan — Solo D&D Engine

A solo Dungeons & Dragons 5e game where an LLM tells the tale and deterministic Python owns all game state and rules. The long-term goal is to feed in a published adventure book, convert it to a structured format, and play it without a human dungeon master.

This document is the plan for an agentic coding system. Read it fully before starting. The tasks are in Beads; a task counts as done only when its "done when" is verified, not when the code is written.

Working project name: `solo_dm` (rename freely before the first commit).

---

## 1. Core principles

1. **Python owns the truth. The model never decides outcomes.** Every state change, dice roll, hit, miss, damage number, door state, inventory change and win condition is decided by deterministic Python.
2. **The LLM has two jobs only:**
   - **Interpreter:** turn the player's free-text action into a structured *intent* (JSON), which Python validates and resolves. It also says which goal the words aim at and whether an approach could plausibly win it (8.3); Python still rolls and decides.
   - **Narrator:** describe the *outcome* that Python already decided, in the voice of a dungeon master.
3. **State changes only through events.** Turn resolution produces events (`DoorOpened`, `DamageDealt`, `ItemTaken`, …). A pure function applies each event to the state. The event log is the source of truth.
4. **Tabletop freedom via fallback.** Any action without a specific rule becomes an ability check: the interpreter proposes the ability and approach, Python sets the difficulty and rolls.
5. **Everything testable without a network.** Dice and the LLM are behind ports. Tests use seeded dice and a fake LLM.
6. **Start minimal, grow by evidence.** Only build rules the current adventures need. The turn log shows which mechanics to build next.
7. **Multiplayer-ready data from day one.** Up to 5 players (Jelle + 4) is a future goal. Multiplayer itself is built later, but the data model must not assume a single player: the state holds a party, every action has an actor, and turn order is a list of actors. Solo play is a party of one.

---

## 2. Decisions (locked)

| Topic | Decision |
|---|---|
| Ruleset | D&D 5e **SRD 5.2** (CC-BY-4.0, credit in README) |
| Rules in v1 | One pre-made character (level 1 Fighter), ability checks, attack rolls, damage, hit points, only the conditions the test adventure needs. No spellcasting, levelling, rests or party members yet. |
| Narration language | English (all data, code and prompts in English too) |
| Host | A Docker container, reachable from the phone only over Tailscale (a Tailscale sidecar container; no public hosting). Runs on the Mac mini under OrbStack; the same image moves unchanged to NixOS (planned for the Mac mini) or a server. Decided by Jelle 2026-11-14: Linux everywhere, and Tailscale rather than Caddy + Authelia because the app spends on a company Claude API key. Supersedes "runs locally on the Mac mini" (2026-11-10). |
| Development | Built by Claude Code in Jelle's box (container on the Mac mini), in a GitHub repo cloned with `ensure-repo`; changes land as PRs via `open-pr`. Where the game runs for phone play: see Host (decided at M6). |
| Model while building | **The latest Claude Sonnet** (now `claude-sonnet-5-6`) via the Anthropic API, for both interpreter and narrator. Decided by Jelle 2027-01-01: Haiku is not strong enough to play with. Live tests run on Haiku while building, then once on Sonnet before a change ships (section 6). A turn costs about $0.015 (measured 2027-01-01); cost is looked at again only if it hurts. |
| Model fallback | If budget becomes a concern: Mistral (preferred) or a router such as OpenRouter. Switching must be a config change plus one adapter class. |
| Interface order | Terminal harness first (development + tests), web app later |
| Web framework | **FastHTML** (HTMX-based), mobile-first |
| Adventure storage | Plain text files (YAML) in git, validated by Pydantic models |
| Campaign storage | One **SQLite** file per campaign: event/turn log + state snapshots. Adventure is copied into it at campaign start (frozen copy). Accessed through `sqlite-utils` (Jelle, 2027-01-01). |
| Lore storage | Markdown files in git with tags; searched via SQLite **FTS5** keyword search. Embeddings only if keyword search visibly misses. |
| Maps v1 | Node map of discovered rooms and connections. Combat positioning near or at a distance, no grid (8.1). |
| Architecture | Two-layer core/infrastructure (ports & adapters), core split by domain, dependency rule enforced by import-linter |
| Multiplayer | Future goal: up to 5 players. v1 is solo, but party, `actor_id` and turn order are built in from M1 (see 3.4). Multiplayer features themselves come later (see 9). |
| Architecture guide | `solo-python-architecture-guide.md` applies for layering, ports, Pydantic-in-core and testing. Its deployment sections (Caddy, Authelia, Granian, `X-Forwarded-User`) do **not** apply: this app runs as one container behind a Tailscale sidecar, with no login of its own. |
| Character at 0 HP | v1: the character is **defeated** and the adventure is lost. No death saving throws, no unconscious state. Revisit when party members exist (someone could then stabilise you). |
| Monster behaviour | Decided by Python, never by the model. Behaviour rules with near and far, per creature (8.1; decided and built 2027-01-01). |

---

## 3. Architecture

### 3.1 Two layers

- **Core** (`src/solo_dm/core/`): pure Python + Pydantic. Rules, game state, events, adventure schema, turn resolution, and abstract *ports*. **No** imports of SQLite, HTTP clients, LLM SDKs, FastHTML, file I/O or any other infrastructure.
- **Infrastructure** (`src/solo_dm/infrastructure/`): implements the ports. LLM adapters, SQLite campaign store, YAML adventure loader, FTS5 lore index, terminal UI, web app, settings loading.

Dependencies point inward only. Infrastructure imports core. Core never imports infrastructure.

**Enforce this automatically** with `import-linter` contracts, run by a pytest test, so `uv run pytest` covers it. A violation fails the build.

Pydantic is allowed and encouraged in core: the same models validate adventure YAML, define game state, and generate the JSON schema the interpreter must output. One source of truth; no duplicate schema files.

### 3.2 Directory layout

```
solo_dm/
├── BUILD_PLAN.md
├── README.md                 # incl. SRD 5.2 CC-BY-4.0 attribution
├── pyproject.toml            # uv-managed
├── settings.yaml             # model provider/name, paths, cost limits (no secrets)
├── .env.solo_dm              # API key, only outside the box — gitignored, filled in by Jelle
├── .importlinter
├── adventures/
│   ├── core_five_rooms/      # smoke-test adventure (always playable start→win)
│   └── scenarios/            # one tiny scenario per feature
├── lore/                     # markdown lore files with tags in front matter
├── srd/                      # SRD 5.2 data needed by the engine (monsters, items)
├── campaigns/                # SQLite campaign files — gitignored
├── evals/                    # ingestion evals and the repo's own test book (8.4)
├── src/adventure_ingest/     # extract/check/assemble/verify/eval for 8.4; imports only solo_dm.core.adventure
├── plugins/adventure-converter/  # 8.4: the converter agent and its skills (Claude Code plugin)
├── src/solo_dm/
│   ├── core/
│   │   ├── rules/            # checks, attacks, damage, conditions, difficulty
│   │   ├── state/            # GameState models, events, apply_event()
│   │   ├── adventure/        # adventure schema (Pydantic), validation helpers
│   │   ├── turn/             # turn pipeline: intent → resolution → events
│   │   └── ports.py          # LLMPort, DicePort, CampaignStorePort, AdventureSourcePort, LorePort
│   ├── infrastructure/
│   │   ├── llm/              # anthropic_adapter.py, mistral_adapter.py (later), fake_llm.py
│   │   ├── dice/             # random_dice.py, seeded_dice.py
│   │   ├── persistence/      # sqlite_campaign_store.py
│   │   ├── adventures/       # yaml_adventure_source.py
│   │   ├── lore/             # fts_lore_index.py
│   │   ├── terminal/         # terminal_game.py
│   │   ├── web/              # FastHTML app
│   │   └── settings.py       # loads settings.yaml + .env.solo_dm
│   └── composition_root.py   # wires adapters into core services
└── tests/
    ├── core/                 # fast unit tests, no I/O
    ├── infrastructure/       # adapter tests (SQLite in tmp dirs, etc.)
    ├── playthroughs/         # scripted playthroughs per adventure/scenario
    └── live/                 # real-model tests, only run on request
```

File names state their purpose (`rules_combat.py`, not `utils.py`).

### 3.3 Ports (defined in core)

| Port | Purpose | Adapters |
|---|---|---|
| `LLMPort` | `interpret(player_input, scene_context) -> Intent` and `narrate(outcome, scene_context) -> str` | `AnthropicLLM`, `FakeLLM` (scripted), later `MistralLLM` / router |
| `DicePort` | `roll(expression) -> RollResult` | `RandomDice`, `SeededDice` |
| `CampaignStorePort` | append events, save/load snapshots, list turns, rewind | `SQLiteCampaignStore`, in-memory fake for tests |
| `AdventureSourcePort` | load and validate an adventure by id | `YamlAdventureSource` |
| `LorePort` | `search(query, tags) -> list[LoreSnippet]` | `FtsLoreIndex`, in-memory fake |

### 3.4 Event-based state

- `GameState` is a Pydantic model: **party** (characters keyed by `character_id`, each with HP, abilities, inventory, conditions, controlling player id), party location, discovered locations, per-entity state (monster HP, alive/dead, attitude), door/lock states, quest flags, turn number, and **turn order** (ordered list of actor ids, used for combat initiative).
- Never write code that assumes exactly one character (no `state.character`, no "the player"). Solo play is a party of one.
- Still to add: each fighter's opponent and distance (8.1), through events.
- Every event carries an `actor_id` (a character or a creature) when an actor caused it.
- Every change is an `Event` subclass with a type and payload. Examples: `MovedTo`, `LocationDiscovered`, `DoorUnlocked`, `DoorOpened`, `ItemTaken`, `AttackRolled`, `DamageDealt`, `CreatureDied`, `CheckRolled`, `AttitudeChanged`, `QuestFlagSet`, `AdventureWon`.
- `apply_event(state, event) -> GameState` is a pure function. It never rolls dice and never calls anything outside core. State models are frozen (`model_config = ConfigDict(frozen=True)`); `apply_event` returns a new state via `model_copy(update=...)`. No mutating methods on state models.
- `initial_state(adventure, party) -> GameState` builds turn-0 state from the adventure data. Replay always starts here.
- Every event carries a `schema_version` (int, starts at 1). Cheap now; it is what makes changing the event format possible once real campaigns exist.
- Rolls are recorded *inside* events (e.g. `AttackRolled` carries the d20 result and modifiers), so replaying the log reproduces the exact game without dice.
- Snapshots are a cache. Invariant, covered by a test: replaying all events from the initial state equals the latest snapshot.

### 3.5 The turn pipeline

```
player input (always tagged with the acting character_id — set by Python
              from the session, never chosen by the model)
  │
  ├─ built-in command? (inv, hp, look, map, help, save, quit)
  │     → answered directly by Python, no model call
  │
  └─ otherwise
        1. Build scene context (current location, visible entities, exits,
           relevant state, lore snippets for tagged entities). Only what
           the party can perceive: undiscovered locations, hidden items and
           secret exits are left out, so neither the interpreter nor the
           narrator can leak or target them.
        2. LLMPort.interpret → Intent JSON
        3. Validate Intent against Pydantic schema
             - invalid → one retry with the validation error, then a
               clarifying question to the player (logged)
        4. Resolve in core: check legality against state and adventure,
           pick the rule (move / attack / take / use / open / talk / search /
           check),
           roll via DicePort, produce events
             - no specific rule → ability-check fallback
             - illegal action (e.g. walking through a locked door) → a
               "Blocked" outcome with a reason, no state change
        5. Apply events → new state
        6. If in combat: Python runs every creature turn that comes before
           the next party member in turn order (see 3.5.1), producing and
           applying more events
        7. Persist events + snapshot
        8. LLMPort.narrate(outcome of steps 4–6) → narration text
        9. Persist narration in the turn log
```

#### 3.5.1 Combat

- Combat starts when a hostile creature and the party share a location (or when someone attacks). Python rolls initiative for every combatant and stores the turn order in state (`CombatStarted` event).
- On a party member's turn, the player's input runs through the pipeline above. On a creature's turn, Python picks the action (see decision "Monster behaviour") and resolves it with the same rules code.
- One player turn plus the creature turns after it produce one narration call, not one per creature.
- Combat ends when no hostile creature in the location is still fighting (dead, fled or surrendered), or the party leaves (`CombatEnded`). Fleeing gives no opportunity attacks in v1.
- A creature in the party's location is in reach of a sword or at a distance (8.1).

### 3.6 Intent schema (starting point)

The interpreter returns one intent per turn. The acting character (`actor_id`) is attached by Python, not produced by the model.

- `action`: one of `move`, `attack`, `take`, `use_item`, `open`, `unlock`, `talk`, `ability_check`, `look`, `search`, `examine`, `wield`, `other`
- `target_id`: id of an entity/exit/item from the scene context (must exist; validated)
- `item_id`: optional
- `ability`: for `ability_check` — STR/DEX/CON/INT/WIS/CHA, optional skill
- `approach`: short free-text description of how the player does it (for logging; never shown to the narrator, 8.3)
- `task_category`: for `ability_check` only — one of a fixed list (e.g. `trivial`, `easy`, `medium`, `hard`) that Python maps to a DC (see 3.7)
- `lore_query`: optional short query (see 3.8)
- `confidence`: low / medium / high. **Low** → Python asks the player to confirm ("Do you mean: …?") instead of resolving. Medium and high resolve. If this rule proves useless in the turn log, drop the field.

The scene context sent to the interpreter lists valid ids, so the model picks from them instead of inventing names.
- `unforeseen`: another way to a goal than the book's own, which could plausibly win it (8.3)

`target_id` may be a challenge. Still to add for 8.1: closing in and backing off, naming a new opponent.

**Compound input** ("I grab the key and run north"): v1 resolves only the first action and tells the player the rest was not done. The turn is tagged `compound=true` in the log, so its frequency decides whether multi-intent turns are worth building.

### 3.7 Ability-check fallback

- Interpreter proposes ability (+ optional skill) and approach.
- **Python sets the DC** from data: base difficulty by the interpreter's `task_category` (a fixed table in core; the model picks a category, never a number), adjusted by entity state (e.g. creature attitude hostile / indifferent / friendly per SRD 5.2 influence rules).
- Python rolls, decides success/failure, and produces events from a small, fixed set of fallback consequences defined in the adventure data (e.g. `on_success: set_flag goblin_allied`). If the adventure defines no consequence, success/failure is narrated with no state change.
- An approach aimed at something the book holds back follows 8.3.
- Every fallback turn is tagged `fallback=true` in the turn log, so it's easy to query which mechanics to build properly next.

### 3.8 Lore

- Markdown files in `lore/`, one per topic, with front matter: `tags: [goblin, faction, ...]`.
- Indexed into SQLite FTS5 at startup (rebuild when files change).
- Two retrieval paths:
  1. **Automatic:** Python pulls lore for tags attached to entities in the current scene.
  2. **On request:** the interpreter may request a lore lookup when the player mentions something unexpected (a `lore_query` field in the intent, resolved before narration).
- Lore is **context only**. It shapes interpretation and narration; it never changes outcomes. Anything mechanical (attitude, HP, DC modifiers) lives in adventure data or state.

### 3.9 LLM adapter and cost control

- Provider, model name, base URL, and max tokens and effort per role (interpreter, narrator) come from `settings.yaml`. No temperature: the current models refuse a non-default one (changed in M3, 2026-11-12).
- **Where the key lives.** Development runs in Jelle's box, which may hold no third-party key. There the adapter calls the Anthropic API through the host's credential broker, which adds the key; `settings.yaml` sets the broker's base URL and no key. Outside the box (e.g. on the Mac mini) the same adapter calls `api.anthropic.com` directly with the key from `.env.solo_dm`. One adapter, two settings; no code path differs.
- Keep prompts provider-neutral; validate structured output with our own Pydantic schema rather than relying on provider-specific features.
- Log every call to a local file: timestamp, role (interpreter/narrator), model, input tokens, output tokens, estimated cost.
- `uv run solo-dm cost` prints spend per day and per campaign.
- Optional hard limit in settings: refuse new model calls above a daily cost cap.

**Known risk, not solved up front:** the narrator may invent state ("the goblin flees", "you find a second key"). The narrator gets only the decided outcome and perceivable facts, which limits this. Jelle flags bad narrations with a built-in `flag <note>` command (stored on the turn) and, wanted since 2027-01-01, a button in the web app; build an automated check only if flags show a pattern.

---

## 4. Data formats

### 4.1 Adventure (YAML)

An adventure is a folder with YAML files, validated by Pydantic models in `core/adventure/`. Starting shape (refine as needed):

```yaml
id: core_five_rooms
title: The Amulet of the Sunken Shrine
start_location: entrance
win_condition:
  flag: amulet_retrieved

locations:
  - id: entrance
    name: Mossy Entrance
    description: >
      Key facts the narrator must include: damp stone stairs lead down,
      a rusted gate stands open to the north.
    exits:
      - id: entrance_to_hall
        to: hall
        direction: north
    entities: []
    items: []
    tags: [shrine]

  - id: hall
    # ...

entities:
  - id: goblin_scout
    srd_ref: goblin              # stats from srd/
    location: guard_room
    attitude: hostile
    tags: [goblin]

items:
  - id: iron_key
    name: Iron Key
    location: hall
  - id: sunken_amulet
    name: Sunken Amulet
    location: shrine
    on_take:
      set_flag: amulet_retrieved

locks:
  - exit: hall_to_shrine
    locked: true
    key: iron_key
    pick_dc: 15
```

Hidden things and loot (M2.5):

```yaml
items:
  - {id: iron_key, name: Iron Key, carried_by: goblin_scout}      # on the body
  - {id: silver_chalice, name: Silver Chalice, location: storeroom,
     hidden: {dc: 15}}
locations:
  - id: storeroom
    exits:
      - {id: storeroom_to_crypt, to: crypt, direction: down, hidden: {dc: 13}}
```

- An item has exactly one of `location` and `carried_by` (an entity id). A carried item cannot be hidden yet (wanted: spotting a hidden knife before it is drawn).
- `hidden: {dc: N}` on an item or exit keeps it out of the scene context until found:
  - **Passive:** on entering a location (and at the start), the party member with the best passive Perception (10 + WIS modifier + proficiency bonus if proficient in Perception) finds every hidden thing there whose DC it meets. No roll.
  - **Active:** the `search` action without a target is one Wisdom (Perception) check; it finds every unfound hidden thing in the location whose DC the total meets. It can be retried, each try a turn. With nothing hidden it still rolls, so a search never reveals that a room is empty.
  - **Bodies:** `search` targeting a dead creature needs no roll; what it carried now lies in its location. A living creature cannot be searched.
- Events: `HiddenFound` (target, method `passive` or `search`), `BodySearched` (target, item ids).

Rule: every id is unique within the adventure, and every reference (exit target, key, location, carried_by) must resolve. The loader validates this and fails loudly.

### 4.2 Campaign SQLite schema (starting point)

- `campaign` — id, adventure id, created at, party snapshot at start
- `players` — player id, display name (one row for solo play)
- `adventure_copy` — frozen adventure data (JSON) copied in at campaign start
- `turns` — turn number, timestamp, actor id, player id, player input, intent JSON, validation result, fallback flag, compound flag, narration text, model call ids, player flag note, superseded marker (rewind)
- `events` — turn number, sequence, event type, actor id, payload JSON
- `snapshots` — turn number, state JSON

Writes for one turn happen in a single transaction.

---

## 5. Interfaces

### 5.1 Terminal harness

- Line-based: narration scrolls, input below. Formatting with Rich.
- Built-in commands answered by Python without a model call: `inv`, `hp`, `look`, `map` (text list of discovered rooms/connections), `flag <note>` (mark the last turn as wrong, see 3.9), `help`, `save`, `quit`.
- Works well over SSH from a phone (short lines, no full-screen layout).

### 5.2 Web app

- FastHTML + HTMX in a Docker container (see Host), reached over Tailscale. No separate auth layer; Tailscale is the perimeter.
- Mobile-first layout: narration stream, input box, quick-action buttons for common actions and built-in commands.
- Character sheet view, inventory view, node map (discovered rooms and connections, current location highlighted).
- Landing page with a menu linking to every screen (campaigns, play, character, map, cost log).
- The web app is a thin adapter: it calls the same core services as the terminal harness. No game logic in route handlers.

---

## 6. Testing strategy

Three levels:

1. **Unit tests (core):** rules, `apply_event`, turn resolution, DC calculation, adventure validation. Seeded dice. No I/O. Milliseconds.
2. **Scripted playthroughs:** run a full adventure through the terminal harness using `FakeLLM` (scripted intents, placeholder narration) and `SeededDice`. Assert on the final state and key events. Free and fast.
3. **Live tests:** a small set against the real model, checking that typical player inputs produce valid intents. Run only via `uv run pytest -m live`, never automatically. They run on Haiku, to test the engine cheaply; when all passes, once on the play model (`SOLO_DM_LIVE_MODEL=play`).

Rules:

- Levels 1 and 2 must pass before any task is marked done.
- **The core five-room adventure must always play from start to win.** It's the smoke test.
- **No new mechanic without a test scenario** in `adventures/scenarios/` that exercises it, with its own scripted playthrough. Once stable, a feature may also be woven into the core adventure, but its scenario stays.
- Event-replay invariant test: replaying events reproduces the latest snapshot.
- Import-linter contracts run with the tests.
- A test checks that no `.env*` file is tracked by git.
- Multiplayer-readiness tests: core rules and turn resolution also run with a party of two characters (both controlled by one test player), and combat turn order works with multiple party members and monsters.

---

## 7. Conventions

- **uv** for dependencies and running (`uv run`); never global `pip install`.
- **pytest** for tests.
- No task runner. Commands: `uv run pytest` (unit, playthroughs, import-linter), `uv run pytest -m live` (real model; deselected by default), `uv run solo-dm play`, `uv run solo-dm web`, `uv run solo-dm cost`, `uv run ruff check`.
- Settings in `settings.yaml`. No API key is ever in the repo or in the box (see 3.9). The code reads an optional key from `.env.solo_dm` (gitignored) only for running outside the box; Jelle fills it in himself.
- One source of truth: no value defined in two places that must match.
- File and module names state their purpose.
- Code, comments, data and prompts in English.
- Fix recurring bug classes at the source, not per instance.

---

## 8. Design by subject

What is left to do, with its "done when", is in Beads (`bd ready`, `bd show`), not here (Jelle, 2027-01-01: the plan says what we build and why). The Beads list lives in Jelle's box. Milestone names (M1 to M9) survive as references from `TEST_RESULTS.md` and the pull requests, which record what was built.

### 8.1 Engine rules beyond the basics (M7)

Beyond combat, checks and hidden things (added for Revenge of Azzinax):
- **Saving throws**: a d20 plus ability modifier (plus proficiency where the character has it) against a DC. Python rolls; the model never picks the DC.
- **Hazards and traps**: a hazard in a location. It can be noticed by passive Perception, or found by searching (as hidden things are now), and it triggers when entered unnoticed: a save against a DC, with damage on a failure. For the falling rocks, the spike pit and the poison mushrooms.
- **Stuck doors**: an exit forced open with a Strength (Athletics) check against a DC, next to locks with a key or a pick DC.
- **Using an item to open something**: using an item at a place sets a flag, and locks can open on a flag. For the coin in the fountain, which opens all the doors of room 3; the coin is used up.
- **A healing potion**: an item with an effect (heal 2d4+2), used up when drunk.
- **A rescue at 0 HP**: an adventure may name a guardian that, once per adventure, brings the hero back to full HP instead of defeat. For Spiritus Magehunter, and an answer to the harsh solo fights of the M6 play test.

**Monster behaviour, near and far** (Jelle, 2027-01-01; built that day). Python applies it, so the same state and dice give the same result. No grid; positions and movement like Gloomhaven maybe later.
- **Distance.** A creature is in reach or at a distance, and a distance is one move: whoever closes in strikes in the same turn. Shooting with an enemy in reach has disadvantage (SRD 5.2).
- **Behaviours**, a list per creature: the book's own on the creature (field `behaviours`, filled by the converter's `creatures` skill), else the stat block's, else the standard: close in and fight to the death.
  - `shoots`: starts at a distance and uses its ranged attack. In reach it draws its other weapon; with Nimble Escape it slips away and shoots again.
  - `closes_in`: the standard, for one whose kind shoots.
  - `ambushes`: unless the party's best passive Perception reaches 10 + its Stealth, the party is surprised (initiative with disadvantage) and its first blow has advantage. An attack on it ends the advantage.
  - `flees` and `surrenders`: at half its hit points or less (Bloodied in SRD 5.2). It leaves what it carried and counts as defeated for a guard. Running from reach gives every hero with a blade in hand one strike, unless it is nimble. One that surrendered and is attacked again fights to the death, and does not count as defeated meanwhile. A first blow at one who runs or gives up before it lands does not land, and is the hero's turn.
- **Pack Tactics**: advantage while another of its side is in reach.
- **It stays on the fighter it is fighting**, and picks another at random only when that one is down or gone (assumed, not asked). A player can draw it off with the action `taunt`, which takes the turn.
- Whoever starts a fight with a blow has had his turn. Until 2027-01-01 a hero who attacked a bystander and won initiative struck twice.
- Each behaviour has a scenario and a scripted playthrough (`tests/playthroughs/test_behaviours.py`).
- Left as it was: the party walks out of a fight without being struck at. Not built: hiding during a fight, and a hero who steps back.

### 8.2 Guards, places and conditions (M8.5)
So that the gold Azzinax follows its book instead of simplifying it (Jelle, 2026-11-16). The other engine gaps are in Beads.

**1. Advantage and disadvantage, and a condition that gives it** (the mushroom gas).
- Every d20 (attack, check, save) goes through one roll function: with advantage or disadvantage it rolls two and keeps the higher or the lower; both at once cancel (SRD 5.2). The roll event carries both dice, so the log and the narration show them.
- `Character.conditions` (in the model, unused so far) gets its events, ConditionGained and ConditionEnded. The first condition: disadvantage on the next attack roll, ability check or save, used up by that roll.
- `Hazard`: damage becomes optional, and a failed save can give a condition. A hazard has damage, a condition, or both.
- Advantage from the situation (Pack Tactics, an unseen attacker) came with the monster behaviour (8.1).

**2. A challenge as the book sets it** (the room 4 platform).
- `CheckConsequence` gets `requires` (point 3), `on_failure` damage (a 10 ft fall is 1d6 bludgeoning, SRD 5.2) and `retry_dc`: the DC for every attempt after a failed one. A failed attempt is an event, so the next attempt knows it.
- A challenge whose `requires` does not hold is not open: the models do not see its goal, and an attempt is blocked with the reason.
- `on_success` can move the hero (`move_to`): jumping onto the platform puts him on it, rather than opening a way he must then still take.

**3. One guard, `requires`, used in four places** (the win at home, Hye-young's offers).
- `requires: {flags, not_flags, defeated}`: flags set, flags not set, creatures dead. One small model, so the converter learns one thing.
- On a challenge (the platform: Azzinax defeated); on an item, which is only there while its guard holds (the potion unless the hero pressed for payment, the 8 sp unless he took the potion); on a use; and on a new location field `on_enter: {requires, set_flag}`: arriving sets a flag. Back in the village with Min-soo freed sets the win.
- Money after the win changes nothing in play, so the 15 sp (unless the 8 sp were taken) belong in the ending the narrator tells, not in an item.
- `verify` reads the guards: a flag or item counts as reachable only when its guard can hold. `not_flags` are a choice the player makes, so verify takes them as holdable.

**4. A place inside a room** (the catwalk in room 8, the platform in room 4).
- `Location.within: <room>`: a part of a room the hero must first reach. It is in `locations.yaml`, not in `map.yaml`'s openings; on the player map it shows the room's cells.
- Its way in and out is an exit pair from `locations.yaml`, as hidden exits are now; a challenge gets the hero there (`move_to`) and its flag opens the pair (`opens_on_flag`), so he can come back down and go up again.
- So the catwalk chest is in plain view on the catwalk, not hidden; and freeing Min-soo is being on the platform (`on_enter`). Containers are not in this design: the chest's contents are items described as in it.

**Converter, test book and gold.**
- The stage schemas follow from the engine models as before; `check`, `assemble`, `verify` and `eval` learn `requires`, `on_enter`, `within`, `move_to`, `on_failure`, `retry_dc` and conditions.
- The Miller's Cellar gets one example of each (skill examples come only from `evals/`): a loft reached by a ladder that can drop you, dust that gives disadvantage, a reward with a guard, a win on coming back. The skills drop these four from their "Engine gaps" and say how to write them.
- The gold Azzinax (a dnd-adventures PR): the win at home, Hye-young's offers guarded, the platform and the catwalk as places within their rooms, the gas as a hazard with a condition.

### 8.3 Read aloud, earned, never told (M8.6)
Decided by Jelle 2026-12-31. In the play test of the gold Azzinax the village text and the item list gave away that Hye-young pays 8 sp if pressed. The fix must work for any secret in any book, not just for coins.

**The rule.** Everything in a book is one of three kinds:

| Kind | When the player gets it | Where it lives |
|---|---|---|
| Read aloud | on entering, or at any time | `description`, names, `activity`, `senses`, lore |
| Earned | after the action that earns it: talking, searching, examining, passing a check | `reveals` on a challenge, or a guard (`requires`) on an item or use |
| Never told | never; it only steers the game | numbers and behaviour the engine uses (DCs, attitudes, stat blocks) |

**Python guards the earned text.** The interpreter is a model: it reads the player's words, in any phrasing, and says which goal they aim at and by what kind of action. No word lists. Python then rolls a check where the book sets one, and only then does the text leave the adventure data.

**An approach the book did not foresee** (Jelle, 2027-01-01), such as a sad story that might move someone to give money. Asking for the same thing in other words is the book's own way and follows its rule. Something else (a story, a threat, a trick): the model judges whether it could plausibly win a goal the book already holds, Python rolls, and success gives exactly what that goal gives. The model never invents money or items and never gives more than the book has. One unforeseen try per goal; the book's own way stays open. The DC comes from 3.7. This is for a goal without a roll: where the book sets a roll, any attempt is that roll with its DC, and is not limited (as built, 2027-01-01).

**Engine.**
- One model, the challenge, carries all earned things. `ability` becomes optional. Without a roll the challenge says which action earns it (`by`: talk, search or examine), and Python checks the action. With a roll, any attempt counts, as now. A challenge as target is resolved before the rules for the action.
- `on_success.reveals`: the text this earns, written to be read by the player. Python shows it word for word, as it shows a room's description, so it cannot be lost or reworded.
- `set_flag` records that it was earned; each revealing challenge has its own flag. The text is looked up from the adventure by flag: no new event and no new saved state for the text (a used unforeseen try is recorded as an event). It goes back into the narrator's scene only where it was earned, or when the player asks what they know. On the turn that earns it the narrator hears only that a text follows: given the text, it retold it (live test, 2027-01-01).
- The narrator gets a chosen list of fields, not the whole turn (`TOLD` in `core/turn/outcome.py`; a test refuses an event without an entry): no goals, no challenge ids, no flag names, and none of the interpreter's own words (`approach`, `lore_query`). Each of these can name a secret. Goals stay with the interpreter, and no text shown to the player repeats one.
- People in the text become creatures that can be talked to: a Commoner stat block from the SRD with their own `name`, attitude friendly. What they are doing (`activity`) is told with the place, since the room's description leaves them out. With `reveals` this is the "what they know and will tell" part of story domain 3; who they are stays there.
- The narrator may answer in character when nothing is earned, but gives no new facts.
- **A place is told, not listed (Jelle, play test 2027-01-02).** On arrival, and once before the first turn (the opening, kept with the campaign), the narrator tells the whole place in prose: description, who is there and what they do, what lies there. That story is always on the page; there are no Exits, Here or Items lists. The buttons say what can be done and who can be talked to, so a way, a person or an item the narrator leaves out is not lost. `look` is free: Python makes the same place into plain sentences. This replaces "entering a room shows it from state".
- **A stranger has no name yet (same play test).** `seen_as` ("old woman") is what the player and the narrator get until a challenge with `tells_name`. `unasked: true` marks what a creature tells by itself to whoever first speaks to it, whatever he says and before any other answer; Python decides that, not a model. What it offers `requires` that flag. So what a person offers unasked is earned by speaking to them, no longer read aloud. On the turn that earns a text the narrator gets the scene as it was without it: no name, no item, no lore that comes with it. `verify` refuses a stranger whose name is in its id or in a text read aloud there.
- The narrator hears of a companion only when the player speaks to them, or at the rescue: nobody has introduced them (dnd-game-bgg).

**Converter, test book and gold.**
- The converter sorts each piece of book text into the three kinds. Boxed read-aloud text, where the book has it, is the first kind. Text for the game master with a condition ("if asked", "if pressed", "on a success") is earned. Lore holds only what anyone may know. When it cannot tell, it treats the text as earned and records the call in the trace.
- `verify` rejects a DC in player-visible text.
- **Spoiler-free comments (Jelle, 2027-01-02, PR #34).** While playing he says which category a text should have. Under the input on the web page, Comment offers the texts he has read: what is told here, what he earned, the last narration. He picks one and where it belongs. The campaign database keeps it, `solo-dm comments` prints it as YAML, and the converter turns each into a fact in the book's `sorting.yaml`, which `verify` holds every later version of the conversion to.
- The sorting is checked without Jelle reading it (8.4, spoiler-free conversion). His point: a book's layout already separates what the game master tells from what he keeps.
- The Miller's Cellar gets an example of earned text and of a person to talk to. The gold Azzinax (a dnd-adventures PR) follows the rule, without the DC 5 for asking about payment.

**Limit.** A model judges whether the player's words match a goal, so a vague question can earn a secret.

### 8.4 Converting a book: a converter agent in Claude Code (M8)
Decided by Jelle 2026-11-14 (supersedes the same day's "separate application" with model steps run by hand or through the API). Converting a book is judgement, not extraction: what is a challenge and what is its goal, which door seals from which side, who belongs to which group. Those were the Azzinax errors, and a stronger model alone would not have caught them. Jelle converts at most four books a year; a flaw is fixed by adding a rule or example to one skill. It runs on his subscription (Fable or Opus), in Claude Code, later Cowork.

**Spoiler-free conversion (Jelle, 2027-01-01).** He plays these books, so the conversion shows him none of their secrets: no questions about a book's content, and no output of it to check. This replaces M8's first design, in which the agent asked Jelle whenever unsure.
- A strong model converts and makes the judgement calls itself; a second model that has not seen its reasoning checks the result against the book; `verify` proves it can be finished; Jelle flags what feels wrong while playing.
- Good traces, so the next book converts better: per conversion the models, the skills' commit, each judgement call with its source passage and reason, the checker's findings, and play flags linked to them. They hold book text, so they stay in `dnd-adventures`.
- An outside checker of another family too: a prompt with which Jelle uploads the book and the conversion to Gemini (or Copilot) and gets findings in a fixed format for Claude to work through, without him reading them.
- He starts the agent with `claude -p`, so he sees only its last message, which holds numbers. The checker is a second agent of the plugin (`conversion-checker`); it gets the book and the result, and may not open the trace.
- Tested first on Azzinax, which he knows, against the hand-checked gold.
- Traces are our own files; evals run with Pydantic Evals, locally, with no hosted tracing service (Jelle, 2027-01-01; not Langfuse; Logfire could be added later). Each conversion names its source file and the file's checksum.

- **An agent, run as the session itself.** `plugins/adventure-converter/` in this repo is a Claude Code plugin: one agent (`adventure-converter`) plus one skill per domain. Jelle starts Claude Code *as* the agent (`claude --agent …`; the exact command, with the plugin, is in the plugin's README), and it decides itself where the book leaves something open, recording the call. Sub-agents are only for heavy, self-contained reading (the map image, a page of stat blocks), and return a draft file plus their open points.
- **The agent's context:** the adventure schema (generated from the Pydantic models, never retyped), the SRD 5.2 monsters and items in `srd/`, the map convention below, and the gold Azzinax only as a description of what good looks like (no book text in this repo).
- **One skill per domain the engine can hold today:**
  | Skill | Writes |
  |---|---|
  | `map` | `map.yaml`: rooms, corridors, openings and what each meets (the convention below), then the locations and exits (with `door: true` where the opening is a door); for a book with a player map also `player_image`, `cell_px` and each location's `cells` (Goal E, see `AdventureMap` in `core/adventure/map_schema.py`) |
  | `challenges` | every check as a challenge: id, goal, ability, skill, DC, what success sets |
  | `creatures` | SRD reference or own stat block, place, attitude, group, activity, the check that talks one round |
  | `items-locks-hazards` | items and their uses, locks on both sides of a door, hazards, the win flag |
  Domains the engine cannot hold yet are listed below as later work; a skill never extracts what no engine field reads.
- **Stage files in `dnd-adventures/ingest/<book>/`,** one per skill, plus `trace.yaml` (sources and checksums, models, the skills' commit, judgement calls with passage and reason, engine gaps, lessons, play flags) and `findings*.yaml` (what a checker found, and the answer to each). A stage can be redone the next day without the rest. The trace is where skill improvements come from: a call made for every book is a rule the skill lacks.
- **The code stays code,** in `src/adventure_ingest/` (command `uv run adventure-ingest`), called by the agent through the shell. It may import the engine's adventure schema (`solo_dm.core.adventure` and the models it uses) and nothing else from `solo_dm`; `solo_dm` never imports it; the architecture test enforces both.
  1. `extract`: PDF (or Fantasy Grounds XML) to text and page images, plus a report of pages that are images with little text (Azzinax page 6). `pymupdf4llm`.
  2. `check <stage>`: validates one stage file at once, e.g. every opening in `map.yaml` has a partner that names it back.
  3. `assemble`: the stage files into one `adventure.yaml`, validated by the engine's schema.
  4. `check trace`: a checker other than the converter's own model has looked, and every finding has an answer. Together with `verify` this is "done".
  5. `verify`, **the hard gate**: the agent is not done until it passes. Every location is reachable; no key is behind its own lock; a locked door is locked on both sides; every id referred to exists; the win flag can be set; every monster has a stat block; every obstacle can be passed by one Fighter's own rolls, or in another way; every flag the win or a lock depends on is set by a challenge, an item or a use, never by a roll the model must guess (Azzinax play test, 2026-11-14).
- **Evals**, `uv run adventure-ingest eval <book>`: a conversion against the gold adventure, field by field (locations, links, monsters and where they are, items, locks, checks, hazards, the goal), as precision and recall per field; and fact by fact against the gold's `sorting.yaml`: is it read aloud, earned or never told, as the book has it (8.3)? They tell whether a change to a skill made conversions better or worse. Every in-game error traced back to conversion becomes an eval case or a `verify` rule.
- **Copyright:** the plugin and its skills hold no book text; examples come from the repo's own small test book (an original adventure, PDF plus map image, plus its gold, in `evals/`). Gold adventures of bought books live only in `dnd-adventures`. `pytest` covers the code (`extract`, `check`, `assemble`, `verify`, `eval`) on the own test book; the agent itself is tested by a conversion and its eval report, not in `pytest`.
- SRD 5.2 versus 2014 stat-block layouts are handled in the `creatures` skill.

**The map step's convention (Jelle, 2026-11-14).** The `map` skill reads the map into a `map.yaml` of named openings; the gold one is `dnd-adventures/revenge_of_azzinax/map.yaml`, whose header carries the full rules.
- Rooms keep the book's number. A room's openings are lettered clockwise from the west end of the north wall: 5a, 5b, … Every opening says which opening it meets (5d = 3b), so a link is checked from both sides, and an opening without a partner is an error `check map` catches.
- Corridors are locations of their own, cut at every junction and numbered C1, C2, … in reading order (north first, then west); their openings are lettered the same way. The map's small letters (a, c, e, …) are features that lie in a corridor, not its name.
- **Every corridor stays a location, also an empty one.** Jelle's reasons: folding empty corridors away needs a check that a corridor is truly empty, and that check can fail; if only corridors with something in them exist, every corridor gives away that something is there; and distance is a game mechanic, e.g. what can be heard from room 9 depends on whether room 2 is next door or 18 m of corridor away. Supersedes the M7 draft of the gold Azzinax, which folded plain corridors into exits.
- An exit's id is its opening's name, and its direction is the wall it is in (two on one wall: the one near a corner takes that corner's diagonal). A corridor's directions point towards each end and are unique within the corridor; those are chosen by hand, so `check` only tests uniqueness.
- A door is two exits, one per side; the engine opens both when one is forced, unlocked or opened by a mechanism (`Adventure.other_side`, found 2026-11-14 while redoing Azzinax).
- Open question: a long corridor can hold features far apart (Azzinax C7: the crater near room 3, the spike pit 100 m on). The engine triggers a corridor's hazard on entering it, from either end. Cut long corridors at features too, or give hazards a position, when a play test shows it matters.

**Domains the engine cannot hold yet (Jelle, 2026-11-14).** Each needs the engine first (a schema field, the narrator or rules using it, a test), then its converter skill. Suggested order:
1. **Story and style:** the arc, tone and setting, as a brief the narrator writes in. Changes how every game feels.
2. **Creature goals:** what a monster or NPC wants, so it acts convincingly (talk, flee, bargain).
3. **NPCs:** who they are, what they know and will tell.
4. **Images:** pictures from the book or generated, shown at the right moment.

### 8.5 Test books and scaling to one player

Built 2027-01-01 as part of `adventure-ingest assemble`, so that it cannot be forgotten. `creatures.yaml` says who the book is `written_for`; the stage files keep the book's own monsters, and `scale.md` lists what each fight was and is.
- An encounter is everyone in one place but friends. Its XP against the party's budget gives its difficulty; one hero of level 1 gets the budget of that same difficulty (SRD 5.2.1, `srd/encounters.yaml`).
- Fewer first: the strongest goes first. Who the story needs stays: a name, a challenge, an item, or the last one a guard asks to be defeated.
- Then weaker: hit points and damage each times the square root of what is over, so the two together match the XP. Armor class and the chance to hit stay the book's.
- `evals/fights.py` plays every fight out 200 times with the game's rules. On the test book made into one for five heroes: six goblins were won 0% of the time and 90% after scaling, an ogre 2% and 50%. Azzinax, written for one hero, is at 65 to 100%. No potion and no guardian are counted.

**Test books in order (Jelle, 2026-11-14).** Skyhorn needs too much engine to come first, so start small and change one thing at a time:

1. **Revenge of Azzinax** (Alexander Thomas): ingestion first. Written for one level-1 player, so no scaling at all.
2. **The Goblin Cave** (Bruno71): scaling next. Written for a party of 5 at level 1-3, with a monster set per level.
3. **Dead Ends: Grungus the Ghoulish** (lowerlevels.ca): later. For 3-5 level-1 players; a spellcasting boss, saving throws, a swamp.
4. Skyhorn Lighthouse (below): last.

The Goblin Cave says "Permission granted to print or photocopy this document for personal use only". The other two's licences are not checked.

**Scaling to one player: shrink the fights when converting (Jelle, 2026-11-14).** Of the three options considered, this one: the conversion computes each encounter's difficulty for the party the book was written for and cuts it to one character's budget (fewer or weaker monsters). It is deterministic, so evals can check it, and the adventure text stays as written. Not chosen for now: Python-run companions (keeps the encounters, more engine work, a step towards multiplayer) and a stronger hero (bends 5e). Scaling is more than combat: the conversion must also check that one Fighter can solve every obstacle (skills a party would share, such as Arcana or Thieves' Tools), alone or through the ability-check fallback: `verify` does, with the numbers of the Fighter the game starts with, for every lock, challenge and hidden thing (2027-01-01). SRD 5.2.1 has the per-character XP budget table (checked 2027-01-01): at level 1 low 50, moderate 75, high 100.

What extracting Revenge of Azzinax gave, and the engine gaps it exposed: `TEST_RESULTS.md`.

**The Secrets of Skyhorn Lighthouse** (chosen first on 2026-11-13, now last) (Arcane Library; 5th level, party of 4-5).
- Where: `1060290-The_Secrets_of_Skyhorn_Lighhouse_V8-1.zip` with the source books (PDF, print-friendly PDF, maps, combat cards, a Fantasy Grounds `.mod`).
- Copyright: a purchased product. The converted adventure goes in the private `dnd-adventures` repo (2026-11-14; was: a gitignored `adventures/private/`); this repo holds code, evals and findings only.
- Sources, use both and compare: the PDF is the real path, read with `pymupdf4llm` from the wheel store (23 pages). The `.mod`'s `db.xml` is clean structured XML (22 story sections, ~6,400 words; 16 NPCs, 4 items, 8 treasure parcels, 8 battles) and shows what PDF extraction loses.
- First extraction eval case: the ligatures fl and fi come out as "2" ("2laps open", "the 2irst turn").
- Scenes: rumours in the harbour; a water elemental attacks the ship; the lighthouse under siege by eelfolk; the caves below (sharks, hostages, the summoning room); aftermath.
- Engine gaps it exposes (engine as of M5): a party of 4-5 at level 5; spells and magic items (Bead of Force, Dagger of Venom, Potion of Water Breathing, Bowl of Commanding Water Elementals); swimming, underwater combat and holding breath; morale (sharks flee below 15 HP); allied NPCs (the ship's crew, Lucien) and NPCs with goals to talk to; travel scenes by ship; non-SRD monsters (four eelfolk) with their own stat blocks; treasure parcels as loot; maps that exist only as images. Which of these the engine gets and which the conversion simplifies away is decided when Skyhorn's turn comes (after the Goblin Cave).

### 8.6 Where adventures live

**Where adventures live (Jelle, 2026-11-14): game and adventure data in separate repos.**
- `dnd-game` (this repo): the engine, web app, ingestion application and tests, plus only the data the tests check the engine with: `core_five_rooms`, the scenarios, their lore, and M8's own small test book.
- `Hopsakee/dnd-adventures` (private, no code): converted books with their gold versions, lore that belongs to a book, and the ingest work folders with the manual model answers. Changed through PRs like this repo.
- The source books (PDFs, maps, zips) stay on Drive: large, unchanging, backed up to the NAS, and never on GitHub. The box gets Jelle's D&D book folder as a read-only mount (Jelle, 2027-01-01). Not in `~/transport` (for temporary files) and not in the Library (it feeds Hopswiki and Recall).
- The game reads adventures from both places: `settings.yaml` gets a second adventures path, and `compose.yaml` mounts a clone of `dnd-adventures` read-only, so no image contains a copyrighted adventure.
- Supersedes "a gitignored `adventures/private/`" (2026-11-13).

---

## 9. Out of scope for now

- Spellcasting, levelling, rests, multiple party members, companions.
- Grid maps and positions (maybe later, on top of near and far).
- Secret-door mechanisms, time cost of searching, a separate Investigation rule.
- Embedding-based (semantic) lore search.
- Reverse proxies, public hosting or separate auth. (Docker is in since M6: see Host.)
- Narration in languages other than English.
- **Multiplayer features** (planned later; data model already prepared):
  - Collecting out-of-combat input from several players into one turn (the main open design question; decide after solo play works).
  - Player identity and sessions in the web app; giving friends access (likely Tailscale machine sharing, still no public hosting).
  - Per-player views and private information (e.g. a note only one player sees).
  - Concurrent input handling (one process resolving one turn at a time; SQLite is sufficient).

---

## 10. How to work

- Take tasks from Beads. Don't start what depends on unverified work. Each change ends with tests passing.
- Build the remaining work in one go, without waiting for a play test in between (Jelle, 2027-01-01). Jelle plays once, at the end, and what needs changing comes out of that; a "Jelle plays" in a "done when" is part of it. Report per piece: what was built, how to try it, what was verified, open questions.
- Write tests alongside the code. Prefer small commits with clear messages.
- If something in this plan turns out wrong or ambiguous while building, stop and describe the problem and options rather than silently deviating.
- Ask before anything irreversible (deleting data, rewriting git history, changing the event format after campaigns exist).

### 10.1 One agent or a team

**Default: one agent, one task at a time.** Use a team (parallel subagents) only when all three hold:

1. **The pieces are independent.** No piece changes a model, schema or file another piece reads. `GameState`, events and rules are shared by everything, so work on them is never split.
2. **Each piece can be briefed in a few lines** and checked on its own output (a test, a validator, an eval).
3. **One agent would fill its context with reading** (many documents, many chapters).

| Situation | One agent or team |
|---|---|
| Engine and web building | One agent. Tightly coupled, sequential by design, small codebase. |
| Review after a large piece | Optional: one reviewer agent that sees the code, not the builder's reasoning. Only when Jelle asks; `open-pr` already runs a security review. |
| Bulk data entry (SRD stat blocks, scenario adventures, lore files) once the schema is stable | A team may help if there are many items; each item is checked by the loader's validation. |
| M8 conversion of a book | One converting agent, plus the independent checker; sub-agents only for self-contained reading (a map, a page of stat blocks), returning a draft and open points. |

A team costs several times the tokens of one agent and each handoff loses detail. When in doubt, one agent.

### 10.2 Which model builds what

Prices per million tokens, input / output (2026-11): Fable 5.2 $8 / $40, Opus 5.5 $4 / $20, Sonnet 5.6 $2 / $10, Haiku 5.5 $0.10 / $0.50. On a subscription, a more expensive model also uses up the usage limit faster (roughly, not exactly by these ratios).

| Model | Use for | Not for |
|---|---|---|
| **Opus 5.5** (default) | All building and design: code, tests, prompts, debugging, planning. | — |
| **Fable 5.2** | Hard, high-stakes thinking where a wrong call is expensive: designing the M8 converter and its evals; running the converter agent on a book; a bug or design problem Opus has failed at twice. Switch for that task, then switch back. | Routine work: twice the price of Opus for no visible gain. |
| **Sonnet 5.6** | The game's runtime model (section 2). While building: mechanical, well-specified work inside a team: transcribing SRD stat blocks into YAML, drafting scenario adventures and lore files against a fixed schema, M8 sub-agents that read one map or one page of stat blocks. | While building: architecture, the core models, anything that sets a pattern others follow. |

Rule of thumb: the model that *decides* is Opus (Fable when stuck); the model that *fills in* against a validator can be Sonnet.
