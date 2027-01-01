# Deckhand design language

Deckhand shares its look with its sister app, [Arcadia](https://github.com/PossiblyPengu/arcadia). Arcadia's
[`DESIGN.md`](https://github.com/PossiblyPengu/arcadia/blob/main/DESIGN.md) is the reference for colour, type, shape,
focus and motion; this file only says how Deckhand applies it. `deckhand/theme.py` holds the values.

## What is shared

- **Colour:** the same two schemes as Arcadia. **Cloud** (light pastels) is the default; ☰ Menu → Dark look switches to
  **Dusk** (pastels on deep violet), and Light look switches back. Pink is the one accent, for the focus ring,
  the main button and progress. The tab chips use Arcadia's pastels and dark inks.
- **Type:** Fraunces SemiBold for titles and the wordmark, Nunito for everything else. Both are bundled in
  `deckhand/fonts` (SIL Open Font License).
- **Shape:** rounded cards, pill buttons and chips.
- **Words:** sentence case ("Found on this Deck"), short and plain. No capitals for emphasis.
- **Controller first:** everything reachable with the D-pad, A/B, L1/R1 and L2/R2, and button hints along the bottom.

## What is Deckhand's own

- **Three tabs** (Home, Get apps, My apps) across the top beside the wordmark, as Arcadia puts its own pages beside its
  wordmark, with pastel chips like Arcadia's settings rail. L1 and R1 switch between them from anywhere. Where Arcadia's
  settings have a rail of setting groups, Deckhand has one place to get things and one for what is there. My apps wears
  the number of updates waiting. Each tab remembers the tile you were on.
- **Tiles** for apps and setup files, all one size: five to a row on the Deck (`tiles.py`). A picture, the name, one short
  line that fits, and at most one mark in the corner ("Update" as a pink pill, "On this Deck" in green, the rest quiet).
- **Every app has a page**, not a dialog: its picture, what it is, the facts (its versions, whether it's in Steam), one
  big button for the most likely next step, and smaller cards for the rest that each say what they do. The controller
  starts on the big button and never on something that removes anything; those are red and come last.
- **Dialogs are for questions** only you can answer: which browser, a password, "Uninstall it?". What an app is and what
  will happen belong on its page.
- **What is being done** shows where the app is, on its tile and its page, with how far it is. You can go on elsewhere
  meanwhile; only an install with its own window, and Update all, keep the screen.
- **The line across the top** of Home says how everything stands, in one sentence and one colour: pink for
  updates, green for up to date, orange for what couldn't be checked, blue for not checked yet. It never says "up to
  date" about something that wasn't looked up, and drops whole apps ("2 more") rather than cutting one in half.
- **Versions** are always shown the same way: what is on the Deck first, then the newest ("0.1.7 → 0.1.10"), in pink only
  when there is something to do. Side by side, they are columns ("On this Deck", "Newest").
- **The menu** is in groups (Your Deck, Steam, Deckhand).
- Services, stores and add-ons keep their own logos and brand colours; Arcadia's pastels are for Arcadia's consoles.

## Keeping the pair in step

When Arcadia's colours, fonts or shapes change, update `theme.py` to match and note it in both repositories' commit
messages. The two apps point to each other: Arcadia is first in Deckhand's Get apps, and Arcadia's Setup has a
"Windows games and stores" step that installs or opens Deckhand.
