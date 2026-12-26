"""What an app's page says and offers. The pages' actions (addons.py, stores.py, streaming.py, programs.py) each make a
View for the apps they know; AppPage (app.py) shows it."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, NamedTuple

from .. import core, streaming, versions


@dataclass
class Option:
    """Something to do with an app: a button on its page."""
    text: str
    sub: str  # what that means, in a few words
    run: Callable[[], None]
    danger: bool = False  # it takes something away
    aside: bool = False  # it changes how something works: like `danger`, never what the controller starts on


class Fact(NamedTuple):
    what: str
    value: str
    tone: str = ""  # "new" (a newer version) or "muted"


@dataclass
class View:
    """An app's page: what it is, how it stands, the one thing you most likely came for, and what else there is."""
    name: str
    line: str
    text: str = ""
    facts: list[Fact] = field(default_factory=list)
    main: Option | None = None
    options: list[Option] = field(default_factory=list)

    def first(self) -> Option | None:
        """What the controller starts on: the main thing, else the first one that can't do harm (None: only "Back")."""
        return self.main or next((o for o in self.options if not o.danger and not o.aside), None)

    def shape(self) -> tuple:
        """Everything of it that shows (to know whether its page has to change)."""
        def seen(o: Option | None):
            return o and (o.text, o.sub, o.danger)
        return (self.name, self.line, self.text, tuple(self.facts), seen(self.main), tuple(map(seen, self.options)))


def version_facts(info: versions.Info) -> list[Fact]:
    """The version on the Deck, and the newest there is."""
    if info.state == versions.MISSING:
        return [Fact("On this Deck", "Not yet", "muted")] + ([Fact("Newest", info.newest)] if info.newest else [])
    newest = {versions.UPDATE: "A newer build" if info.rebuilt else info.newest,
              versions.ITSELF: "Updates itself"}.get(info.state) or info.newest or info.words or "Not known"
    tone = "new" if info.state == versions.UPDATE else "" if info.newest else "muted"
    return [Fact("On this Deck", info.have or "Yes"), Fact("Newest", newest, tone)]


def steam_fact(state: str) -> Fact:
    """Whether it's in Steam. `state`: shelf.OnDeck.in_steam."""
    said = {"in": "Added", "sent": "Sent to Steam", "yours": "Added by you"}.get(state, "Not added")
    return Fact("Steam library", said, "muted" if state == "out" else "")


def update_words(info: versions.Info) -> str:
    """An update button's label: "Update to 0.1.10", or "Update" when it has no number of its own."""
    return f"Update to {info.newest}" if info.newest and not info.rebuilt else "Update"


def version_words(info: versions.Info) -> str:
    """What there is to say about its versions besides the numbers ("" when they say it all)."""
    if info.state == versions.UPDATE and info.rebuilt:
        return f"Flathub has a newer build of {info.name} {info.have}."
    if info.state == versions.ITSELF:
        return ("Deckhand gets the newest one before Xbox Cloud Gaming starts." if info.id == streaming.BETTER_XCLOUD
                else f"{info.name} updates itself when you open it.")
    if info.state == versions.LATER:
        return f"{info.name} {info.newest} is out, but isn't offered to this Deck yet. It usually is within a day."
    if info.state == versions.UNKNOWN and info.failed:
        return f"The last check for updates couldn't look it up: {info.failed}"
    return ""


def sentences(*parts: str) -> str:
    """The parts that say something, one after another."""
    return " ".join(p for p in parts if p)


def counting(status, title: str) -> Callable[[int, int], None]:
    """A download's progress(done, total), told as words ("Downloading Arcadia…  12 MB of 80 MB") and a percentage."""
    report = getattr(status, "progress", lambda pct: None)
    xfer = core.Transfer(title)
    report(-1)

    def progress(done: int, total: int) -> None:
        if total:
            status(xfer.text(done, total))
            report(done * 100 // total)
    return progress


def busy(status, text: str) -> None:
    """Something that has no percentage."""
    status(text)
    getattr(status, "progress", lambda pct: None)(-1)
