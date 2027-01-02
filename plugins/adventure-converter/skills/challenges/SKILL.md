---
name: challenges
description: The challenges step of converting an adventure for solo-dm. Writes challenges.yaml - every ability check the book sets that changes something, and every text the hero earns by asking, searching or looking closely, as a challenge with an id, the goal the hero pursues, ability, skill and DC or the action that earns it, the flag success sets, the text it reveals and where it puts the hero, what must hold first, what failure costs and the DC of a retry, placed at a location or a creature (the check that talks a creature round). Use in the adventure-converter's step 5.
---

# Challenges: challenges.yaml

Schema: `adventure-ingest schema challenges`. Example:
`../dnd-game/evals/millers_cellar/stages/challenges.yaml`.

A challenge is a goal the hero can attempt, and how the book lets them reach
it: a check, or an action. The models in the game see the goal, and any attempt at it rolls this
check: so the goal decides when the check is rolled. In the Azzinax play test a
missing goal meant the game asked for the wrong roll.

## One challenge

- `at`: the place where it can be attempted, or the creature it is about.
- `id`: short and descriptive, `turn_millstone`, `persuade_grist`.
- `goal`: what the attempt achieves, as the hero's aim, in a few words: "turn
  the jammed millstone a full circle". Not the method: pushing it and levering
  it with a beam are both attempts at that goal.
- `ability`, `skill` (lower case, `athletics`), `dc`: as the book says. A check
  the book sets without a DC: leave `dc` out, so the engine sets it from the
  task's difficulty.
- `on_success: {set_flag}`: the flag a lock (`opens_on_flag`) or the win reads.

## Earned texts

What the book tells only after something ("if asked", "if pressed", "on a
success", "a hero who looks closely") is a text the hero earns:

- `on_success.reveals`: that text, written for the player and shown to them
  word for word. Spoken words in quotes, in the speaker's voice; no DC, no
  "the hero may", nothing the text does not itself give. Your own words, not
  the book's.
- **Without a roll,** `by` instead of `ability`: the action that earns it.
  `talk` for asking someone, `search` for going through something, `examine`
  for looking closely at one thing. No `skill`, `dc`, `retry_dc` or
  `on_failure` then.
- **With a roll,** `ability`, `skill` and `dc` as for any check, plus `reveals`.
- `goal`: what the hero is after, wide enough for a player who does not know
  the answer: "be paid for the help", not "get the five silver from the
  wheel". The player never sees it, but it decides which questions count.
- `set_flag`: a flag of its own, set by nothing else. An item that is only
  there after this (the coins she counts out) has `requires: {flags: [it]}`.
- One challenge per thing to learn. Three things a person knows are three
  challenges, so asking about one does not give the others.
- Someone who answers only once something happened: `requires`.
- **Told by themselves:** a person in need, a boaster, a guard with a warning. `by: talk`
  and `unasked: true`: whoever speaks to them gets this text first, whatever he says.
  `tells_name: true` when they say who they are in it (creatures with `seen_as`), and
  then the text holds the name. Hints, offers and directions the book lets them give
  freely belong in it too. Everything else they can be asked, and what they hand over,
  has `requires: {flags: [it]}`, so that it cannot come first.

Examples in the test book's `stages/challenges.yaml`: `hear_her_out` (unasked),
`ask_to_be_paid` (a person), `ask_about_bolts` (a monster), `study_millstone` (a thing).

## Not a challenge

- A check to notice or find something: that is `hidden: {dc}` on the item,
  exit or hazard.
- A saving throw against a trap: a hazard (`items-locks-hazards`).
- Forcing a stuck door or picking a lock: the lock's `force_dc` or `pick_dc`.
- A check whose success changes nothing and tells nothing: leave it out. One that
  tells something the book holds back is an earned text, above.

## Talking a creature round

The check that makes a creature give in, hand something over or let the hero
pass is a challenge `at` that creature. Its flag is what the talk wins (the
goal item, an open door). When the book leaves open what a successful talk gets:
what the creature guards or holds that the hero is after, and nothing more. That is
a call for `trace.yaml`.

## A challenge as the book sets it

Write what the book says; these are not calls:

- `requires`: when it can be attempted at all. `defeated: [creature ids]`
  (only once the guards are dead), `flags: [...]` (only after something),
  `not_flags: [...]`. Until it holds the game does not offer the goal.
- `on_failure: {damage_dice, damage_type}`: what a failed attempt costs. A
  fall is 1d6 bludgeoning per 3 m (10 ft), SRD 5.2.
- `retry_dc`: the DC of every attempt after a failed one, when the book
  lowers it ("once fallen, they know which rungs hold").
- `on_success: {set_flag, move_to}`: `move_to` puts the hero in a place, for
  a climb or a leap that takes them somewhere (a place inside a room, skill
  `map`). The flag opens the inner exits, so going back needs no roll.

Example: `climb_to_loft` and `persuade_grist` in the test book's
`stages/challenges.yaml`.

## One Fighter plays alone

A book for a party counts on its wizard for Arcana and its rogue for a lock. The
hero here is one level-1 Fighter (`../dnd-game/srd/characters/`), and `verify`
refuses an obstacle he cannot pass. Then, in this order:

1. Look for another way the book gives: a key, someone who knows, a way round.
2. Leave `dc` out: the engine sets it from how hard the hero's approach is.

Say so under `engine_gaps` or as a call, with the DC the book has.

## Before you go on

```bash
uv run --project ../dnd-game adventure-ingest check challenges ingest/<book_id>
```

Then every flag in `items.yaml` (`opens_on_flag`, `win_condition`) must be set
by a challenge, a use or `on_take`: `assemble` reports a flag nobody sets.
