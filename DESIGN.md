# Deckhand design language

Deckhand shares its look with its sister app, [Arcadia](https://github.com/PossiblyPengu/arcadia). Arcadia's
[`DESIGN.md`](https://github.com/PossiblyPengu/arcadia/blob/main/DESIGN.md) is the reference for colour, type, shape,
focus and motion; this file only says how Deckhand applies it. `deckhand/theme.py` holds the values.

## What is shared

- **Colour:** the same two schemes. **Dusk** (pastels on deep violet) is Deckhand's default, because it is mostly used in Game
  Mode; **Cloud** (light pastels) is Arcadia's. ☰ Menu → Light look or Dark look switches between them. Pink is the one accent, for the focus ring,
  the main button and progress.
- **Type:** Fraunces SemiBold for titles and the wordmark, Nunito for everything else. Both are bundled in
  `deckhand/fonts` (SIL Open Font License).
- **Shape:** rounded cards, pill buttons and chips.
- **Words:** sentence case ("Found on this Deck"), short and plain. No capitals for emphasis.
- **Controller first:** everything reachable with the D-pad, A/B, L1/R1, and button hints along the bottom.

## What is Deckhand's own

- The home screen has six cards (Start, Install, Games, Stream, Tools, Installed) where Arcadia's settings have a rail of
  setting groups. A card with updates waiting wears a mark: a pill in its corner, or just the number on its picture when
  the card is short.
- **The line across the top** of the home screen says how everything stands, in one sentence and one colour: pink for
  updates, green for up to date, orange for what couldn't be checked, blue for not checked yet. It never says "up to
  date" about something that wasn't looked up, and drops whole apps ("2 more") rather than cutting one in half.
- **Versions** are always shown the same way: what is on the Deck first, then the newest ("0.1.7 → 0.1.10"), in pink only
  when there is something to do. Side by side, they are columns ("On this Deck", "Newest").
- **Status pills** on every row say what is on the Deck ("Installed", "Not installed"), or "Update".
- **An app's dialog** has its picture and name, then tiles with the facts (its versions, whether it's in Steam), then what
  can be done, the most useful first. The words say only what the tiles don't.
- **The menu** is in groups (Your Deck, Steam, Deckhand).
- Services, stores and add-ons keep their own logos and brand colours; Arcadia's pastels are for Arcadia's consoles.

## Keeping the pair in step

When Arcadia's colours, fonts or shapes change, update `theme.py` to match and note it in both repositories' commit
messages. The two apps point to each other: Arcadia is first in Deckhand's Games, and Arcadia's Setup has a
"Windows games and stores" step that installs or opens Deckhand.
