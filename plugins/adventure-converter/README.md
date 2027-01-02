# adventure-converter

A Claude Code plugin that converts a published D&D adventure (a PDF and its
map) into an adventure solo-dm can play, without showing you what is in it: you
still have to play it (BUILD_PLAN § 8.4).

| Part | Does |
|---|---|
| agent `adventure-converter` | converts, makes the judgement calls, records them in `trace.yaml` |
| agent `conversion-checker` | a second model that checks the result against the book, without the first one's reasons |
| `outside-checker.md` | a prompt for the same check by Gemini or Copilot |
| skill `map` | `map.yaml` (rooms, corridors, openings, cells) and `locations.yaml` |
| skill `creatures` | `creatures.yaml` and `creatures/<id>.yaml` stat blocks |
| skill `items-locks-hazards` | `items.yaml`: items, locks, hazards, uses, the win flag |
| skill `challenges` | `challenges.yaml`: every check that sets a flag, every earned text |

The skills call `uv run adventure-ingest` (in `src/adventure_ingest/`) for
everything that is code: `trace`, `extract`, `schema`, `check`, `assemble`,
`verify`, `eval`. The plugin holds no book text; its examples are dnd-game's own
test book in `evals/millers_cellar/`.

## Before the first run

- dnd-game and dnd-adventures cloned side by side (`~/src/dnd-game`,
  `~/src/dnd-adventures`), and `uv sync` run once in dnd-game.
- A folder that holds only the book: the PDF and its maps. It stays out of git.

## Convert a book

From the dnd-adventures root, so the files land in `ingest/<book_id>/`:

```bash
cd ~/src/dnd-adventures
BOOK=~/Downloads/goblin_cave
claude -p "Convert the book in $BOOK. Book id: the_goblin_cave." \
       --model fable \
       --plugin-dir ../dnd-game/plugins/adventure-converter \
       --agent adventure-converter:adventure-converter \
       --add-dir ../dnd-game "$BOOK" \
       --permission-mode acceptEdits \
       --allowedTools "Bash(uv run *)" "Bash(mkdir *)" "Bash(ls *)" Read Write Edit Glob Grep Skill Agent
```

- **`-p` keeps it spoiler-free:** you see only its last message, which holds
  numbers. Without `-p` every file it reads and writes scrolls over your screen.
- `--model fable`: your strongest model converts (BUILD_PLAN § 10.2); the checker
  runs on Opus.
- `--add-dir` lets it read dnd-game's examples and the book's folder.
- The agents' names need the plugin prefix.

It is done when it reports that `verify` and `check trace` pass. See for yourself,
also without spoilers as long as they pass:

```bash
uv run --project ../dnd-game adventure-ingest verify ingest/the_goblin_cave
uv run --project ../dnd-game adventure-ingest check trace ingest/the_goblin_cave
```

### After an outside check

With `findings_gemini.yaml` saved as `outside-checker.md` says, the same command
with another task:

```
claude -p "Answer the findings in ingest/the_goblin_cave/findings_gemini.yaml. The book is in $BOOK." ...
```

### When something feels wrong while playing

Tell it in the same way, in your own words: "Play flag for the_goblin_cave: the
door gave way at once." It adds the flag to `trace.yaml` with the call or finding
behind it, and that is where a better rule for the skill comes from.

### A book for a party

The fights are cut down to one level-1 hero by code (in `assemble`), which keeps the
difficulty the book gave each of them. See how your Fighter would do, without names:

```bash
uv run --project ../dnd-game python ../dnd-game/evals/fights.py ingest/the_goblin_cave
```

### When a text was in the wrong category

Did the game tell you at once what you should have earned, or the other way round?
Open **Comment** under the input on the game's web page, pick the text, and pick where
it belongs: told right away, earned first or never told. Later, give all your comments on
the book to the converter (the game runs in Docker on the Mac mini; without Docker
it is `uv run solo-dm comments ...`):

```bash
cd ~/src/dnd-adventures
(cd ../dnd-game && docker compose exec -T solo-dm solo-dm comments --adventure the_goblin_cave) \
  > ingest/the_goblin_cave/comments.yaml
```

and run the same command as for a conversion with the task "Work through
ingest/the_goblin_cave/comments.yaml. The book is in $BOOK." Each comment becomes a
fact in `sorting.yaml`, so `verify` fails if a later version gets it wrong again.

## What it leaves in `ingest/<book_id>/`

All of it holds the book's secrets: do not open it before you have played.

- the stage files above, and `adventure.yaml` assembled from them
- `scale.md`, for a party's book: what each fight was and is
- `trace.yaml`: the book's files and their checksums, the model, the skills'
  commit, every judgement call with its passage and reason, engine gaps, lessons,
  play flags
- `findings*.yaml`: what a checker found, and the answer to each
- `eval.md` when a gold conversion of the book exists
- `extract/` (the book's text and pictures): ignored by git

To play it, start a campaign with `ingest/<book_id>` as the adventure, or move the
folder next to the other adventures in dnd-adventures.

## Trying out a change to a skill

Convert a book that has a gold, and compare `eval.md` with the one before. Nothing
the agent can reach may come from the gold: a trial once read a checklist of the
gold's door pairs that lay next to the book (2026-11-16). So give it a
dnd-adventures folder without the gold and earlier trials, and a copy of dnd-game
without `tests/`, BUILD_PLAN.md and TEST_RESULTS.md, which mention the gold.
