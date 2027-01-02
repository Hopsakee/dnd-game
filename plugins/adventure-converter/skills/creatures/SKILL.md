---
name: creatures
description: The creatures step of converting an adventure for solo-dm. Writes creatures.yaml (who is where, their attitude, group and activity, and the guardian) and a stat block in creatures/ for every creature the SRD folder lacks, from SRD 5.2 or 2014-style stat blocks. Use in the adventure-converter's step 3.
---

# Creatures: creatures.yaml and creatures/*.yaml

Schemas: `adventure-ingest schema creatures` and `adventure-ingest schema
stat-block`. Example: `../dnd-game/evals/millers_cellar/stages/creatures.yaml`
and `stages/creatures/old_grist.yaml` (read from a stat block printed as a
picture, `book/old_grist.png`).

## creatures.yaml

One entry per creature, not per kind: two goblin warriors are `goblin_1` and
`goblin_2`.

- `written_for: {heroes, level}`, once at the top: who the book is for ("4-5
  characters of 1st to 3rd level": the larger number, the lowest level), or
  `{heroes: 1, level: 1}` for a solo book. A book with a monster set per level: take the set of that
  level. Write every monster of it; `assemble` cuts the fights down afterwards.
- `srd_ref`: the stat block's id. The engine's SRD stat blocks are the files in
  `../dnd-game/srd/creatures/`; for anything else write `creatures/<id>.yaml`.
  Check that folder, do not assume a monster is there because it is in the SRD.
- `location`: a place id from `map.yaml`. A creature the book places at a
  corridor letter goes in that corridor.
- **People count.** Anyone in the text the hero can talk to (the quest-giver,
  a villager, a prisoner) is a creature, not a sentence in the room's
  description: `srd_ref: commoner` unless the book gives a stat block, their
  own `name`, usually `friendly`, and an `activity`. What they tell when asked
  is a challenge at them (skill `challenges`), never in `activity`.
- `name`: only for someone with a name of their own, also when their stat block has the
  same one (Old Grist). Without it the game shows the stat block's name.
- `seen_as`: what the hero sees before they say who they are, a few words without an
  article: "old woman", "young woman". The game calls them that until the challenge with
  `tells_name` (skill `challenges`). Needed for everyone with a `name` the hero has
  not heard yet and who would tell it. Leave it out for someone the hero already
  knows of, or who never says it.
- `id`: after `seen_as`, not after the name: `old_woman`. Ids reach the game's models.
- `attitude`: `hostile` when it attacks on sight; `indifferent` when it talks,
  waits or ignores the hero first; `friendly` when it helps.
- `activity`: what it is doing when the hero arrives, in your words, as the rest of a
  sentence that starts with who it is: "sits at the table counting coins". Told until
  it turns hostile, to everyone who walks in: only what can be seen, never why, who
  they are or what they want.
- `group`: creatures that fight together get the same group: attack one and all
  turn hostile. When the book does not say whether a lurking creature joins a
  fight: it does if it can see it. That is a call for `trace.yaml`.
- `tags`: only when the book groups creatures with places (a smugglers' hideout).
- A check that talks a creature round (persuade, intimidate, bribe) is a
  challenge: the `challenges` step writes it at the creature.
- `guardian`: someone who rescues the hero at 0 hit points, with how many times.
  Only when the book has such a helper.

- `behaviours`: how it fights, when the book says so, in place of what its stat block
  has: a list of
  - `shoots`: starts at a distance and uses its ranged attack ("archers on the
    ledge"); caught in reach it draws its other weapon, or slips away if nimble;
  - `closes_in`: goes for its sword although its kind shoots;
  - `ambushes`: lies in wait. Unless the hero's passive Perception beats it, he is
    surprised and its first blow has advantage. Only with attitude `hostile`;
  - `flees` or `surrenders`, when down to half its hit points. What it carried stays
    behind, and it counts as defeated. Of the two the first listed counts.

  Silent book: leave it out. It then closes in and fights to the death.

The engine cannot hold yet: a creature the hero finds by searching, one that
appears on a trigger, allies that fight. Place such a creature where it is when
the hero meets it, and list it under `engine_gaps` in `trace.yaml`. When the
book says who talks first and who joins the fight (the leader talks, a
lurking helper attacks once the hero turns hostile), that is `indifferent` in one `group`, not
a call.

## A stat block: creatures/<stat_block_id>.yaml

- `armor_class`, `hit_points` (the average, not the dice), `abilities` (the
  six scores, not the modifiers).
- `initiative_bonus`: SRD 5.2 prints "Initiative +2"; a 2014-style block does
  not, so use the DEX modifier.
- `challenge_rating`: as printed ("1/4", "2"). `assemble` needs it for a party's book.
- `attacks`: melee and ranged, its usual one of each kind first. SRD 5.2 writes "Melee Attack Roll: +4 ... Hit: 5 (1d6 +
  2) Slashing damage"; 2014 writes "Melee Weapon Attack: +4 to hit ... Hit: 5
  (1d6 + 2) slashing damage". Either way: `attack_bonus: 4`, `damage_dice: 1d6`,
  `damage_modifier: 2`, `damage_type: slashing`. A damage without a modifier has
  `damage_modifier: 0`.
- A ranged attack ("Ranged Attack Roll", "Ranged Weapon Attack") also has
  `ranged: true`. `advantage_dice`: dice added when the roll had advantage.
- `traits`: `nimble_escape` and `pack_tactics`, when the block has them.
- `stealth`: the bonus, when Stealth is among its skills.
- `behaviours`: only when the block itself says how the kind fights.
- `not_implemented`: every other trait, spell or reaction the engine
  cannot use, by name, so the narrator does not invent it.
- A stat block printed as a picture: `extract.md` lists its page. Read the
  image, enlarged if need be. A number you could not read for certain is a call in
  `trace.yaml`: check it against the others (AC with armor and DEX, the attack
  bonus with ability and proficiency).
- A monster the book only cites (MM p. 318): the SRD's stat block. Not in the SRD:
  write it from what you know of that edition, and make it a call.

## Before you go on

```bash
uv run --project ../dnd-game adventure-ingest check creatures ingest/<book_id>
```

Then count: every creature the book names in a room or corridor has an entry,
and every `srd_ref` has a stat block.
