"""My apps: what is on the Deck, in which version, and what is waiting to be updated. A opens an app's page. Not a
launcher: programs are played from Steam."""
from __future__ import annotations

from pathlib import Path

from .. import core, updates, versions
from ..tiles import Pill
from ..widgets import label
from .tab import TabPage
from .threads import SizesThread

ORDERS = ("newest", "name", "size")  # Y cycles them
ORDER_LABEL = {"newest": "Newest first", "name": "A to Z", "size": "Largest first"}
PINS = "installed_pins"  # state: ids of the programs pinned to the front


class MinePage(TabPage):
    title = "My apps"
    key = "mine"

    def __init__(self, win):
        super().__init__(win)
        state = win.paths.state()
        self.order = state.get("installed_order") if state.get("installed_order") in ORDERS else ORDERS[0]
        self.pins = {str(p) for p in state.get(PINS) or () if isinstance(p, str)}
        self.sizes: dict[str, int] = {}  # a program or an unfinished install → the room it takes
        self.versions: dict[str, str] = {}  # program → the version its .exe carries ("" when it says none)
        self.thread: SizesThread | None = None
        self.all_btn = Pill("Update all", 38, 17, 17, slot=lambda: self.win.update_all())
        self.all_btn.set_on(True)
        self.again_btn = Pill("Check for updates", 38, 17, 17, slot=lambda: self.win.check_updates_again())
        self.said = label("", "muted", wrap=False)
        self.head_row.addWidget(self.all_btn)
        self.head_row.addWidget(self.again_btn)
        self.head_row.addSpacing(8)
        self.head_row.addWidget(self.said)
        self.head_row.addStretch(1)
        self.unfinished = self.add_section("Didn't finish")
        self.ready = self.add_section("Ready to update")
        self.rest = self.add_section("On this Deck")
        self.body.addStretch(1)

    def head_widgets(self):
        return [self.again_btn, self.said, *([self.all_btn] if self.updatable() else [])]

    def updatable(self) -> list[str]:
        return [i for i in self.win.waiting() if updates.by_itself(i)]

    def about(self, app: core.App) -> str:
        """A program's line: its version when it says one, and the room it takes."""
        size = core.human_size(self.sizes[app.id]) if app.id in self.sizes else ""
        return ", ".join(t for t in (self.versions.get(app.id), size) if t) or "Windows program"

    # ── listing them ─────────────────────────────────────────────────

    def refresh(self) -> None:
        win, deck, text = self.win, self.win.deck, self.searching.casefold()
        state = win.paths.state()
        waiting = win.waiting()
        ids = [i for i in deck.mine(set(waiting)) if text in deck.name(i).casefold()]
        ready = [i for i in waiting if i in ids]
        rest = self._ordered([i for i in ids if i not in ready and i not in deck.leftovers])
        self.unfinished.show_tiles(self.app_tile(i, state, True) for i in ids if i in deck.leftovers)
        self.ready.show_tiles((self.app_tile(i, state, True) for i in ready),
                              f"Ready to update  ·  {len(ready)}" if len(ready) > 1 else "Ready to update")
        total = sum(self.sizes.get(i, 0) for i in ids)
        self.rest.show_tiles((self.app_tile(i, state, True) for i in rest),
                             f"On this Deck  ·  {ORDER_LABEL[self.order]}"
                             + (f"  ·  programs take {core.human_size(total)}" if total else ""))
        self.none.setText(f"Nothing on this Deck goes by “{self.searching}”." if text and not ids else "")
        self.none.setVisible(not ids)
        self._show_standing(state)
        self.measure()

    def _show_standing(self, state: dict) -> None:
        checking, itself = self.win.updates_checking(), self.updatable()
        self.again_btn.set_text("Checking…" if checking else "Check for updates")
        self.all_btn.set_text("Update all" if len(itself) > 1 else "Update now")
        had = self.all_btn.hasFocus()
        self.all_btn.setVisible(bool(itself) and not self.search_open)
        if had and not itself:
            self.again_btn.setFocus()
        checked = self.win.updates_checked_line()
        infos = [self.win.info(i, state) for i in versions.catalog() if i in self.win.have]
        title, parts, tone = updates.standing(infos, bool(checked))
        if checking:
            said = ""
        elif tone == "alert":  # (what couldn't be looked up)
            said = f"{title}  ·  {parts[0]}"
        else:
            said = "  ·  ".join(t for t in (title if tone == "ok" else "", checked or "Not checked yet") if t)
        self.said.setText(said)

    def _ordered(self, ids: list[str]) -> list[str]:
        """The pinned ones first, A to Z, then the rest in the chosen order."""
        def name(i: str) -> str:
            return self.win.deck.name(i).casefold()
        pinned = sorted((i for i in ids if i in self.pins), key=name)
        ids = [i for i in ids if i not in self.pins]
        if self.order == "name":
            ids.sort(key=name)
        elif self.order == "size":
            ids.sort(key=lambda i: -self.sizes.get(i, -1))
        return pinned + ids

    def y(self) -> None:
        """Y: the next order: newest first, A to Z, largest first."""
        self.order = ORDERS[(ORDERS.index(self.order) + 1) % len(ORDERS)]
        self.win.paths.remember(installed_order=self.order)
        self.refresh()
        self.win.update_hints()

    def more_hints(self):
        return [("Y", "Sort", self.y)]

    def enter(self) -> None:
        super().enter()
        self.win.look_up_if_old()

    def first(self):
        return self.all_btn if self.all_btn.isVisible() else super().first()

    # ── pins ─────────────────────────────────────────────────────────

    def toggle_pin(self, app: core.App) -> None:
        pinned = app.id in self.pins
        self.pins ^= {app.id}
        self.win.paths.remember(**{PINS: sorted(self.pins)})
        self.win.flash(f"{app.name} unpinned" if pinned else f"{app.name} pinned to the front of My apps")
        self.win.changed()

    def forget(self, app_id: str) -> None:
        """An uninstalled program's pin goes too, and what was measured."""
        self.sizes.pop(app_id, None)
        self.versions.pop(app_id, None)
        if app_id in self.pins:
            self.pins.discard(app_id)
            self.win.paths.remember(**{PINS: sorted(self.pins)})

    # ── the room programs take, and their versions ───────────────────

    def measure(self) -> None:
        """Count what isn't known yet, in the background."""
        deck = self.win.deck
        programs = [a for a in deck.library if a.kind == "program"]
        items = [(a.id, core.app_paths(a)) for a in programs if a.id not in self.sizes]
        items += [(k, [d]) for k, d in deck.leftovers.items() if k not in self.sizes]
        exes = {a.id: Path(a.exe) for a in programs if a.id not in self.versions}
        if self.win.closing or not items and not exes:
            return
        if self.thread is not None:
            if {k for k, _p in items} <= {k for k, _p in self.thread.items}:
                return  # (it's counting these already)
            self.thread.requestInterruption()  # it clears self.thread when it's done; never touch a dead one
        t = SizesThread(items, exes)
        t.size.connect(self._on_size)
        t.version.connect(lambda key, version: self.versions.__setitem__(key, version))
        t.finished.connect(lambda: self._measured(t))
        self.thread = t
        t.start()

    def _on_size(self, key: str, size: int) -> None:
        self.sizes[key] = size
        self.win.measured(key)

    def _measured(self, t: SizesThread) -> None:
        if self.thread is t:
            self.thread = None
            if not self.win.closing:
                self.win.show_page_again()  # (the totals, and largest first again)
        t.deleteLater()
