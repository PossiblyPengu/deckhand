"""The UpdatePage."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QProgressBar, QVBoxLayout

from .. import core, updates, updater
from ..widgets import button, label
from .common import PAGE_MARGINS, Page


def _download_text(part: str, version: str) -> str:
    """The words while this part's download is the one going on."""
    if part == "deckhand":
        return "Downloading…"
    if part == "ge-proton":
        return f"Downloading {updates.label(part, version)}…"  # ("Downloading GE-Proton10-30…")
    return f"Downloading {updates.NAMES[part]}…"


class UpdatePage(Page):
    title = "Update"

    def __init__(self, win):
        super().__init__(win)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(14)
        self.heading = label("", "h1")
        lay.addWidget(self.heading)
        self.notes = label("", "dim")
        lay.addWidget(self.notes)
        lay.addStretch(1)
        self.status = label("", "status")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = button("Cancel", "danger", self.back)
        row.addWidget(self.cancel_btn)
        self.restart_btn = button("Restart Deckhand", "primary", self._finish)
        self.restart_btn.setMinimumWidth(260)
        row.addWidget(self.restart_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.finished = False
        self.deckhand_updated = False
        self.parts: dict[str, str] = {}  # id → its version, for what this run updates (in the page's order)

    def _reset(self, heading: str, notes: str, status: str) -> None:
        self.finished = False
        self.deckhand_updated = False
        self.heading.setText(heading)
        self.notes.setText(notes)
        self.notes.setVisible(bool(notes))
        self.status.setText(status)
        self.xfer = core.Transfer(status)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.cancel_btn.show()
        self.cancel_btn.setEnabled(True)
        self.restart_btn.setText("Restart Deckhand")
        self.restart_btn.hide()

    def reset(self, update: updater.Update) -> None:
        """Deckhand's own update (its banner, or Menu → Updates when only it has one)."""
        self.parts = {"deckhand": update.version}
        self._reset(f"Updating to Deckhand {update.version}", update.notes, "Downloading…")

    def reset_run(self, parts: dict[str, str], notes: str = "") -> None:
        """Menu → Updates' run: the parts it updates (Deckhand, Arcadia, Nexus Launcher, Solstice, GE-Proton), one
        after the other. `notes`: Deckhand's, when it's one of them."""
        self.parts = {p: parts[p] for p in updates.SELF_UPDATES if p in parts}
        labels = [updates.label(p, v) for p, v in self.parts.items()]
        first = next(p for p in updates.RUN_ORDER if p in self.parts)
        self._reset(f"Updating to {updates.joined(labels)}", notes if "deckhand" in self.parts else "",
                    _download_text(first, self.parts[first]))

    def on_phase(self, text: str) -> None:
        """The next download starts: progress is counted from its start again."""
        self.xfer = core.Transfer(text)
        self.status.setText(text)
        self.bar.setRange(0, 0)

    def on_status(self, text: str) -> None:
        """Something other than bytes moving ("Adding Arcadia to Steam…"): the bar is busy, not a percentage."""
        self.status.setText(text)
        self.bar.setRange(0, 0)

    def on_progress(self, done: int, total: int) -> None:
        if total:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(done * 1000 / total))
            self.status.setText(self.xfer.text(done, total))
        else:
            self.status.setText(self.xfer.text(done))

    def on_done(self) -> None:
        """Deckhand alone is in: all that is left is to restart."""
        self.finished = True
        self.deckhand_updated = True
        self.heading.setText(f"Updated to Deckhand {self.parts.get('deckhand', '')}")
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        self.status.setText("✓  Update installed. Restart to use the new version.")
        self.cancel_btn.hide()
        self.restart_btn.show()
        self.restart_btn.setFocus()
        self.win.update_hints()

    def on_run_done(self, result) -> None:
        """Menu → Updates' run is over: what went in, which ones failed, and one restart when Deckhand was updated."""
        self.finished = True
        done = {p: updates.label(p, result.parts[p].version) for p in self.parts
                if p in result.parts and result.parts[p].version}
        self.deckhand_updated = "deckhand" in done
        lines: list[str] = []
        failed = False
        for part in updates.RUN_ORDER:
            if part not in self.parts:
                continue
            if part in done:
                lines.append(f"✓  Deckhand {self.parts['deckhand']} updated. Restart Deckhand to use the new version."
                             if part == "deckhand" else f"✓  {done[part]} updated")
            elif part in result.parts and result.parts[part].error:
                failed = True
                lines.append(f"✗  {updates.NAMES[part]} failed: {result.parts[part].error}")
        updated = [done[p] for p in updates.SELF_UPDATES if p in done]
        self.heading.setText(f"Updated to {updates.joined(updated)}" if updated else "Update failed")
        self.status.setText("\n".join(lines))
        if failed:
            self.bar.hide()
        else:
            self.bar.setRange(0, 1)
            self.bar.setValue(1)
        self.cancel_btn.hide()
        self.restart_btn.setText("Restart Deckhand" if self.deckhand_updated else "Done")
        self.restart_btn.show()
        self.restart_btn.setFocus()
        self.win.update_hints()

    def _finish(self) -> None:
        if self.deckhand_updated:
            self.win.restart_after_update()
        else:
            self.win.go_home()

    def enter(self) -> None:
        (self.restart_btn if self.finished else self.cancel_btn).setFocus()

    def hints(self):
        how = "Later" if self.finished and self.deckhand_updated else "Done" if self.finished else "Cancel"
        return [("A", "Select", self.win.nav_activate), ("B", how, self.back)]

    def back(self) -> None:
        if self.finished:
            self.win.go_home()
        else:
            self.win.cancel_update()
