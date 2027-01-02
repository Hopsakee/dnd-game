# Test results and findings

What play tests, trial conversions and extraction showed. The decisions that came out of them are in `BUILD_PLAN.md`.

## Before M7: what extraction gave, and the engine gaps Azzinax exposed

**Revenge of Azzinax: what extraction gave (2026-11-14, `pymupdf4llm`, 8 pages, 1,367 words).**
- Text: a hook (a village, an old woman, a kidnapped grandson), a forest encounter (2 baboons), and a dungeon guide table: 9 rooms and 8 corridor features (a, c, e, i, m, n, r, s). The goal is clear: defeat Azzinax in room 4 and free Min-soo.
- **The connections are only on the map.** Room entries say which wall and what kind of door, but mostly not where they lead (only "leads to room #5" and the like for a few). The graph comes from the map image (`Lair of Azzinax 01`, 1751×2251 PNG, grid). The gold standard is drawn by hand; automatic extraction from map images is a separate question.
- **The stat blocks are images.** Page 6 (Azzinax, Goblin Runt, Modified Goblin, Spiritus Magehunter) extracts as an empty heading. They need a vision model or hand entry. An eval case: the extracted text must not silently miss a page of stat blocks.
- Monsters: baboons and crawling claws (Monster Manual; whether they are in SRD 5.2 is not checked), plus four homebrew stat blocks.

**Engine gaps Azzinax exposes** (engine as of M6). What the engine gets and what the conversion simplifies away is decided in BUILD_PLAN.md, M7:
- Traps and hazards with saving throws (falling rocks DEX 15, poison mushrooms CON 15, a spike pit). The engine has no saving throws and no traps.
- Conditions: disadvantage on the next roll.
- Ranged attacks (shortbows, darts). Combat is melee only.
- Stuck doors to force (a STR check); the schema has locks with a key or a pick DC, not "stuck".
- A puzzle: a coin tossed into the fountain opens all doors of room 3. There is no currency, and "use this item here" does not unlock exits.
- An ally, Spiritus Magehunter: gives advice, restores the hero to full HP once at 0 HP, and fights in the final battle. Also an answer to the harsh solo fights seen in the M6 play test (one goblin fight in seven is lost, 2,000 runs).
- Consumables and rests: a healing potion (2d4+2); a short or long rest after the baboons.
- Magic items with an effect: Ring of Safety (+1 saving throws), Cursed Warhammer (-1d4 damage).
- Talking before a fight: Azzinax talks first; the Goblin Runt ambushes if the hero turns hostile.
- A check with a precondition and a cost: after Azzinax is dead, Acrobatics DC 10 to reach the platform, or fall 10 feet.
- Money as a reward (sp, gp, gems).
- Places outside the dungeon: the village and the forest path.

## M7: after the first phone play test

**After the first phone play test (Jelle, 2026-11-14).** Fixed in M7: freeing Min-soo could not be won (the check fired only for DEX and the interpreter could not see it; now a challenge with a goal), the narrator's memory (last three turns; creature activity out of room descriptions), talking to the guardian, the Runt joining the fight (`group`), the hero's own purse, leaked planning (`<narration>` tags), no initiative in the narration. Deferred by Jelle until after M7, built in Goal E (2026-11-15):
- Money as amounts (8 sp, spend 1) instead of purses as items. *Built:* `Coins` per denomination on the character (the Fighter starts with 18 gp); an item with `coins` is money, taken into the purse; a location's `uses` can `pay` coins, cheapest first; the party's money is the pack item `coins`. Scenario `coin_purse`.
- Choosing a weapon (wield a carried one); weapon stats for found weapons, and the Cursed Warhammer's -1d4. *Built:* an item with `weapon` stats joins the weapons when taken; the `wield` action; `damage_penalty` dice are subtracted from each hit. Wielding takes the turn in a fight. Scenario `cursed_hammer`.
- Doors on the map; the book's own player map, revealed as the party explores (needs room outlines in `map.yaml`). *Built:* `door: true` on exits, a door mark on the node map (filled while shut); `map.yaml` takes `player_image`, `cell_px` and `cells` per location, and the web map shows the image clipped to the discovered locations and the openings out of them, the node map folded under it. The clip is client-side: the image address shows the whole map (no image library in the box to crop it). Scenario `player_map`, image drawn by `scripts/draw_player_map_scenario.py`.

## M8: findings and the first trial conversion

**Findings (2026-11-15).**
- `verify` on the engine's own scenarios: `core_five_rooms`, `coin_purse`, `fountain_and_potion`, `locked_door` and `stuck_door` lock only the side the hero comes from. Harmless there (the far side is reached only through that door) and they are engine fixtures, not conversions, so the rule stays strict and the scenarios stay as they are.
- **Trial conversion of Azzinax** (`dnd-adventures/ingest/revenge_of_azzinax/`): headless, `claude -p` with the plugin and agent, Opus 5.5, about 8 minutes, 70 turns, $2.35 at list price. All checks and `verify` pass. Eval against the gold: recall 1.00 on every field except items (0.88: the book lets Hye-young pay with the potion *or* 8 sp, and the gold has both) and map openings (0.93: the off-map openings lettered the other way round). 12 questions with their guesses in `questions.md`. The transcript shows it never opened the gold or this plan before `eval`.
  - A first run scored the same, but the skills then held examples taken from the gold Azzinax (an activity, a challenge's id and goal, the fountain): hints at the answer key. The examples now come from the test book only, and the second run is the one kept. **Rule: examples in the skills come from `evals/`, never from a gold of a bought book.**
  - Lesson added to the `map` skill: off-map openings are lettered clockwise by direction, like a room's.
  - The headless start needs `--add-dir ../dnd-game <book folder>`; without it, listing those folders is refused (the first run worked around it).
  - An agent alone cannot test the eval's honesty: Azzinax is the only book with a gold, and the agent that built the skills had read it. Jelle's own conversion of a second book (The Goblin Cave) is the real test.
- **Jelle's answers to the trial's 12 questions (2026-11-16).** Eight guesses stand. The rest:
  - Three questions asked what the book answers (who starts the fight, Hye-young's payment, the platform); the engine could not hold the answer, so the agent asked instead. Rule now in the agent: the book is clear but the engine cannot hold it is not a question but an "Engine gaps" line (the section is renamed from "Simplified").
  - A door locked on one side is locked on both, without asking, unless the book explains why it opens from one side only. Now in `items-locks-hazards`.
  - The win is bringing Min-soo home (C): that is what Hye-young asked, and the reward is paid there. Rule now in the agent: the win is where the hook ends. The gold sets the win on the platform; it changes when the engine can hold "back home after freeing him".
  - The catwalk chest is not hidden but out of sight: one chest holding the agate and 7 gp, in plain view once the hero climbs the rope (DC 10 Athletics). Jelle's suggestion: the catwalk as a place of its own, reached by the rope. Rules now in `items-locks-hazards` (out of sight is not `hidden`; a container is one thing).
  - The mushroom gas: do what the book says, so the engine needs advantage and disadvantage; never invent damage. The platform: DC 10 Acrobatics, a 10 ft fall on failure, DC 5 for every retry, as the book has it.
  - On the whole "Simplified" list: "possible, but in the final game we really don't want to need this." Simplifications are engine work to do, not a state to accept.
- **Engine gaps from the trial.** The four Jelle named go in BUILD_PLAN.md, M8.5; the rest wait until after M9: containers (the catwalk chest holding the agate and 7 gp); hidden creatures and surprise (the Runt, the goblin behind the statue); ranged attacks, Nimble Escape, Pack Tactics; magic item effects (Ring of Safety +1 saves); an ally who advises, gives a short rest and fights (Spiritus); short and long rests; creatures that arrive on a trigger (room 1's extra goblins).
- Not built: reading Fantasy Grounds XML in `extract` (no book in the queue needs it before Skyhorn).
- `claude plugin validate --strict` passes; the plugin-directory notes (no LICENSE, no icon) matter only for publishing it.

## M8.5: findings

**Findings (2026-11-16).**
- Before M8.5 a challenge's flag never opened a door locked on that flag: only uses did. The test book's millstone would not have opened the bolted door in play. A challenge now sets its flag the way a use does, so doors open, and the win follows.
- Not built as planned: "an attempt is blocked with the reason" while a requirement fails. The models do not see a goal that is not open, so they cannot aim at it; an attempt is an ordinary fallback roll that changes nothing (seen in the `ledge_leap` playthrough).
- **Trial conversion of Azzinax with the M8.5 skills** (headless, Opus, about 7 minutes, 58 turns, $2.21): all checks and `verify` pass; eval 1.00 precision and recall on all 12 fields. Before `eval` it read only the book, the test book's stages, the SRD and the schemas. 6 questions (was 12): three the book leaves open (the off-map places, the baboon and claw numbers, the stuck-door DCs) and three that only confirm what the book says (the platform needs only Azzinax, a failed rope climb costs nothing, reaching Min-soo frees him). Rule added to the agent: a guess that is just the book is a note, not a question; not yet tried in a run.
  - A run before it was thrown away: the book's folder given to `--add-dir` was `~/transport/dndgame/`, which also holds `azzinax_openings.md`, a checklist of the gold's door pairs, and the run read its first 20 lines. The plugin README now says the folder must hold only the book.
  - What a 1.00 does not cover: `eval` does not compare cells, `at`, directions, descriptions, attitudes, groups, the guardian, uses other than the win, or a guard's flags (only that an item has one). And the skills were written by a session that knew the gold; The Goblin Cave, with no gold anyone has read, stays the real test.
- One live test (key narrated as lock-picking) failed once and passed on its rerun and in the next full run: the model is not deterministic, and nothing in this milestone touches it.

## M8.6: why

**Play test of the gold Azzinax (Jelle, 2026-12-31).** The village description and the item list gave away that Hye-young pays 8 sp if pressed. This led to M8.6.

## M8.6: findings

**Live tests (2027-01-01).** 17 new cases on the scenario `earned_telling`, part of 58 in all.
- Haiku 5.5: 58 of 58 pass. Sonnet 5.6: 57 of 58. The one failure (stowing a carried ring read as `take`) was the test's own fault: its state had the ring in the pack and on the floor at once. With that fixed it passed three times out of three on Sonnet; the whole suite was not run again there, because the day's cap of $1.00 was reached. The cleanup after it (no prompt changed) has not been run live.
- Both models see what the player is after without a word list: "What's in it for me?" earns what Wenna pays, "how old is the mill?" and a search of the yard earn nothing.
- First version: the narrator got the earned text and was told not to repeat it. Haiku repeated it in 4 of 5 cases. Now it hears only that a text follows, and no test has seen a repeat since.
- The two models judge differently what could plausibly work: doing a handstand to be paid was worth a roll to Haiku, and not to Sonnet.

**Gold Azzinax against the rule.** Besides Hye-young's payment three more things gave something away: the cracked ceiling in the description of the cave entrance (the falling rocks are to be noticed, DC 10), and the ids `cursed_warhammer` and `ring_of_safety`, which the narrator sees. Not solved: a cursed weapon's `-1d4 damage` shows in the inventory as soon as it is taken.

## M8, spoiler-free: findings

**Trial conversion of Azzinax, with nobody to ask (2027-01-01).** Headless, Fable as the converter and Opus as the checker, 11 minutes, 73 turns, $5.42 at list price (the trial of 2026-11-16: 7 minutes, $2.21, without a checker). It asked nothing, its last message names nothing from the book, and `verify` and `check trace` pass. The copy of dnd-game it worked in had no gold and no plan, and its transcript shows it read only the book, the test book and the schemas.
- **Sorting: 20 of 20 facts as the book has them.** At first 19: the gold's words for the empty grave did not match its phrasing ("no coffin, no bones"), so the pattern is now wider.
- **Eval: one real difference.** Items, locks, hazards and the goal score 1.00. The passage that runs off the map became a corridor of its own, where the gold makes it an opening: recall 0.93 on links and openings. The rest is extra, not wrong: the children, the freeing of the boy and the spirit as people to talk to.
- That one corridor renumbered all later ones, and the eval then gave links 0.40. It now knows a corridor by its cells on the map.
- **The checker found 10 things; 3 led to a fix** (a potion still on offer after the pay was asked, the boy's screams not heard on entering, a history nobody could ask for), 3 were rejected with the passage, 4 are engine gaps. None was invented.
- Rules added to the skills: a passage off the map's edge, whose cell an archway is, a check that blocks the only way. To the agent: one command per call (nine were refused), and no hint about a gap in the last message. Not yet tried in a run.
- Not tested: a book without a gold. That is Jelle's own conversion of The Goblin Cave.

## Monster behaviour: findings

**Live tests (2027-01-02, 01:01).** 62 of 62 pass on Haiku 5.5 and on Sonnet 5.6, one run each ($0.04 and $0.70). Four are new: two ways to draw a monster off a friend are read as `taunt`, a creature that fled is told as gone with its key left lying, an ambush is told as a surprise. This was also the first full run since the cleanups after M8.6.
- Not covered live: a surrender, and two or more monsters that each do something else in one turn.

**Found while building.** A hero who attacked a bystander and won initiative struck twice, because the first blow did not count as a turn. The fights eval had the same advantage in it, and skipped ambushes: for an ambush it said 94% won where the game gives 76%.

**Comment box (2027-01-02, Jelle's comment on PR #34).** In games played at random on all 18 scenarios, every text the box offers was on a screen before (`tests/playthroughs/test_comment_box.py`). The first version offered an item's description while only its name was showing. The same test found an older bug: a trap that had gone off could still be found by a search, and the fallback storyteller crashed on it.
- Known limit: what someone is doing (their `activity`) can no longer be commented on once they fight or are dead.
- Not tested: the converter working through real comments.

**Cleanup review of the whole PR (2027-01-02).** Two bugs came out of it, both fixed with a test. A creature that had surrendered and was attacked again still counted as defeated, so its guard stood open while it was swinging. And the blow that opens a fight landed on a target that had fled or given up just before it. Fight rates and random games gave the same numbers before and after the cleanup.

## Play test of the gold Azzinax after PR #38 (Jelle, 2027-01-02)
He got as far as the first screen. Every turn failed: Anthropic refused the key on the Mac mini (401), and the page showed the raw error. What he could read was wrong too:

| What he saw | What changed |
|---|---|
| The story is folded away | It is always on the page; the folding panel is gone |
| The village reads like a data file: name, Exits, Here, Items | The narrator tells the place in prose; exits and items are buttons only |
| Hye-young's name and her grandson's story before he has met her | She is "an old woman" who sobs; speaking to her gives her plea and her name |
| A button to take her potion on arrival | The potion is there once she has offered it |
| The raw 401 error | "Anthropic refused the API key. Check ANTHROPIC_API_KEY in .env.solo_dm" |
| Test campaigns he cannot remove | A Remove button; flags and comments of a removed campaign are kept |

Live tests: 68 of 68 on Haiku. On Sonnet only the village and the forest were played, as the day's cap was reached; the full Sonnet run is still to do. The cleanup after that run changed nothing the models see: the same random games in every adventure gave 8,859 identical records before and after.

Found while testing on Haiku: the narrator named Spiritus Magehunter, whom nobody had introduced (now left out until spoken to), and 4 of 40 replies had the story before an empty pair of `<narration>` tags, which showed as a blank turn (fixed).
