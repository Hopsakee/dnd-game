# The outside checker

A check by a model of another family (Gemini, or Copilot), which makes other
mistakes than Claude does. You upload, copy one block into a file without reading
it, and the converter works through it.

**Before you upload:** look at the book's licence or the shop's terms. A free
book, or one you bought and may process for yourself, is one thing; "no AI" or "no
third-party services" is another, and then you skip this step. Use an account
that does not train on what you upload. WDODelta's Copilot is for work, not for this.

1. Start a new chat and upload: the book's PDF, its maps, and from
   `ingest/<book_id>/` the files `adventure.yaml` and `map.yaml`.
2. Paste the prompt below.
3. The answer starts with a count. Below it is one block: use its copy button, do
   not read it, and save it as `ingest/<book_id>/findings_gemini.yaml`
   (any name that starts with `findings_`).
4. Let the converter answer it (README, "After an outside check").

````text
You check a converted role-playing adventure against the book it was made from.
Uploaded: the book (PDF and maps), and the conversion (adventure.yaml, map.yaml).
I am going to play this adventure, so I must not see anything from it. Write your
answer in exactly this form:

First line, in plain text: "Findings: <total> (given_away <n>, withheld <n>,
missing <n>, invented <n>, wrong <n>)". Then one code block, and nothing before,
between or after them. Everything about the book goes inside the code block.

Read the whole book first, its maps and pictures too, and list for yourself what
it holds place by place: who is there, what lies there, every door and how it
opens, every check with its difficulty, every trap, what people know, where the
story ends. Then compare the conversion with your list. Report only:

- given_away: the player reads every name (of a creature with "seen_as" only that), description, activity and senses, and
  every item without "requires" or "hidden", on walking in. One of these tells what
  the book gives only to a hero who asks, searches, looks closely or succeeds, or
  only to the game master.
- withheld: what the book reads aloud, or anyone would see, is missing there or
  only given later.
- missing: in the book, not in the conversion.
- invented: in the conversion, not in the book.
- wrong: another number, place, direction, ability or amount; a door that leads
  elsewhere; an ending that is not the book's.

Do not report: wording and style; anything you cannot point to a page for; and
what the game cannot hold: resting, creatures found by searching or coming on a trigger,
allies that fight, magic items' bonuses, containers, rewards after the ending. A book
for a party was cut down to one hero on purpose: do not report fewer creatures, or
weaker ones (their stat block then has "scaled_from").
Comments in the files that start with # are not part of the adventure.

The code block is YAML in this form, with every text in double quotes:

checker: "<your model name>"
findings:
  - id: <short_snake_case, unique, starting with out_>
    stage: <map, locations, creatures, items or challenges>
    kind: <given_away, withheld, missing, invented or wrong>
    passage: "<the page, and what the book says there>"
    problem: "<what the conversion has instead, and where>"

stage is the part it concerns: map (rooms, corridors, doors' places), locations
(names, descriptions), creatures (monsters, people, their numbers), items (things,
coins, locks, traps, the ending), challenges (checks, and what is told after one).
If you find nothing: findings: []
````
