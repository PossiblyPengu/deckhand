<img src="assets/deckhand.png" width="96" alt="deckhand. logo">

# deckhand.

**Install Windows programs and games on your Steam Deck. Pick the installer; the program ends up in your Steam library.**

Deckhand is an installer, not a launcher: once something is installed you play it from Steam like anything else.

1. Open Deckhand. Setup files in Downloads, on the Desktop or on an SD card/USB drive are already on screen. Pick one, or **Browse files**.
2. Click through the installer as usual.
3. Done: the program is in your Steam library, with its icon and library artwork.

Built for the Deck: it opens on six big cards (**Start · Install · Games · Stream · Tools · Installed**): move with the D-pad, **A** opens one and **B** brings you back to them. Full controller support (D-pad/stick to move, **A** select, **B** back, **X** browse, **☰** menu, **L1/R1** to page through long lists), big touch targets, button hints along the bottom, and full screen in Game Mode. It shares its look with its sister app [Arcadia](https://github.com/PossiblyPengu/arcadia) (`DESIGN.md`: soft pastels, rounded cards and pill buttons, Nunito and Fraunces). Dusk, the dark scheme, is the default; **☰ Menu → Light look** switches to Cloud.

## Start: a checklist for a new Deck

**Start** is a checklist like Arcadia's Setup screen. Its ring counts the two things every Deck needs: Deckhand in your
Steam library, and Proton for Windows games. With those, your Deck is ready and Start says **All set up**. Below them is
what you can pick from, none of it needed: a game store, a Windows program, retro games with Arcadia, game streaming
(Solstice counts too) and Decky Loader. Each shows **Done** once it's on the Deck (however it got there) and
takes you to where it's set up. Games, Stream, Tools and Installed show each entry's status the same way, as a
pill on its card.

## Typing with a controller

Where Deckhand needs text (an admin password, a SteamGridDB key, a program's name), **A** on the box brings up Steam's own
on-screen keyboard in Game Mode, and a dialog with a text box opens it by itself. It types into the box, and its Enter
confirms. If it doesn't appear, press **STEAM + X**. (`DECKHAND_OSK=1` uses a keyboard built into Deckhand instead:
**A** types, **B** deletes, **X** space, **Y** shift, **☰** done.)

Programs Deckhand starts no longer inherit Steam's overlay library, so their output isn't full of
"gameoverlayrenderer.so cannot be preloaded" lines.

## What it does for you

- **Picks Proton:** GE-Proton if you have it, otherwise Proton Experimental or the newest Proton installed (including on the SD card). If you have none, it offers a one-tap install through Steam.
- **Checks ProtonDB before installing:** the **Install &lt;name&gt;?** sheet shows what ProtonDB says about the game whose name Steam's store search matches the setup file's, under the installer's size — its tier and the share of reports that say it runs well, e.g. `ProtonDB: Gold · 78% of 1,204 reports say it runs well`, or that it has no reports for this name. The lookup runs in the background and the sheet waits no more than about two seconds for it: offline, or when no store match turns up, there is simply no line. Answers are kept in Deckhand's state for a week per name, so the same installer isn't looked up twice.
- **Runs Proton the way Steam does**, inside the Steam Linux Runtime, so installers that download files work. If the runtime isn't installed yet, it offers a one-tap install through Steam.
- **Gives each program its own Windows setup (prefix)**, so one program can't break another.
- **Shows your internal storage as D: in the installer.** Proton normally offers only C: and Z: ("rootfs", SteamOS's small read-only system partition), which makes installers complain about space. While installing, Z: is hidden and D: is your home folder. Z: comes back afterwards so the program runs normally.
- **Finds the installed program** from the shortcuts its installer made, skipping uninstallers, redistributables and crash reporters. If it can't tell, it shows its best guesses with their icons. Launches it the way its shortcut does, with the same arguments and start folder.
- **Adds it to Steam — once.** While Steam is running, Deckhand hands the program to Steam itself (the same hand-off SteamOS's own "Add to Steam" uses) — no restart needed — and never touches Steam's shortcut file: editing it behind a running Steam gets undone, or turns into duplicate shortcuts. If Steam hasn't saved its list yet, the program shows as "Sent to Steam" rather than being sent again. With Steam closed, the file is edited directly. Nothing that's already in Steam is added a second time. The program's own icon is used, and library artwork is generated (capsule, wide, hero, logo) so it doesn't show up as a blank tile; artwork you added yourself (SteamGridDB, Decky…) is never overwritten. If Steam files the shortcut under an ID of its own, Deckhand moves the artwork to it.
- **Adds it to the Desktop Mode app menu** (under Games), removed again on uninstall.
- **Quick install:** for installers made with Inno Setup, NSIS or MSI (most of them), Deckhand offers **Quick install**: the installer uses its own default choices and there is nothing to click. **Install** still shows the installer's own steps, for when you want to pick the folder or options. If a quick install leaves nothing behind, Deckhand says why and removes what it made.
- **Opens archives:** pick a `.zip`, `.7z`, `.rar` or `.iso` (Install → Browse files, drag and drop, or Open With) and Deckhand unpacks it, finds the setup file inside, and installs from that. The unpacked copy is deleted afterwards. `.zip` needs nothing extra; the others use `bsdtar` or `7z` if the Deck has one.
- **Searches the folder when browsing:** in Browse files, **X** opens a search field above the list (Steam's keyboard in Game Mode) and filters the folders and files by name as you type, ignoring case; "Up one folder" stays first, a search that finds nothing says so and how many entries are hidden, an empty folder still says there is nothing to pick, and **B** closes the search and lists everything again.
- **Opens where you left off:** Browse files starts in the last folder you had open (picked a setup from or backed out of) when it's still there, otherwise in Downloads. The Downloads, Desktop, Home and SD card buttons stay at the top to jump to any of them in one press, and **Choose the program** still starts in its C: drive.
- **Sorts the files:** in Browse files, **Y** cycles the order: **A to Z** (today's), **newest first** (the setup file just downloaded at the top) and **largest first** (by the size beside each file). Folders stay first (A to Z) and "Up one folder" stays first; a line under the folder path says which order is shown, and the order is remembered for the next visit, including **Choose the program**. A search still filters by name and the matches keep the chosen order. Each setup file also shows when it was downloaded beside its size — e.g. “setup.exe    1.2 GB · 2 days ago” (or “today”) — in every sort order, with a tooltip hinting at it on a narrow row; folders keep their rows as they are.
- **Says what went wrong:** when an installer reports an error, the install log and the "Nothing was installed" page say what its exit code usually means (cancelled, another install running, damaged file…).
- **Frees space afterwards:** one tap deletes the installer, including GOG-style `.bin` parts.
- **Handles programs that need no install:** if the file *is* the program, it's added as-is — with its folder, if you want (portable programs usually need the files next to them).
- **Picks up interrupted installs:** if an install never finished (Deckhand was closed mid-install, the Deck turned off…), it shows up under Installed programs as an unfinished install: **Finish setup** adds what it installed to Steam without reinstalling, or delete it to free the space. Deckhand also offers this when it opens, and never touches a folder whose installer is still running.
- **Records DirectX setup errors:** if the installer runs Microsoft's DirectX setup, its own error log is copied into Deckhand's install log. (That setup often reports errors under Proton; Proton already includes DirectX, so programs usually run anyway.)
- **Shows real progress:** how much the installer has written so far and how fast, with an estimate against the installer's size for big installs, and a heads-up when nothing is happening because the installer is waiting for you. Flathub downloads show a percentage.
- **Downloads carefully:** every download (store installers, Proton, Visual C++/.NET fixes, add-ons) shows its speed and time left, carries on where it stopped if the connection drops (it retries a few times), never keeps a file that is shorter than the server said, and checks there is room on the disk before it starts.
- **Checks what it downloads:** where a release publishes a checksum (GE-Proton, Arcadia, Nexus Launcher, Solstice, Deckhand's own updates), the file must match it, and a checksum that can't be read, or doesn't list the file, stops the download instead of being skipped. Where none is published, Deckhand says so. Every add-on download is written to `~/.local/share/deckhand/logs/downloads.log` with its version, where it came from and how it was checked.
- **Keeps the Deck awake while installing** (when the system allows it), so a long install isn't paused by sleep.

## Games

The **Games** section is every way to get games onto the Deck, under headings: **Retro games** (Arcadia), **Game
launchers** (Heroic, Lutris, itch, Prism Launcher), **Xbox PC games** (Nexus Launcher), **PC streaming** (Solstice)
and **Windows stores**. Each ends up in your Steam library. For a store, sign in the first time you open it, then
install and play its games from inside it:

| Store | How |
| :--- | :--- |
| **Heroic Games Launcher** (Epic Games, GOG, Amazon), **itch**, **Prism Launcher** (Minecraft: Java Edition) | Linux apps: installed from Flathub the way Discover does it (so Discover keeps them updated), then added to Steam with their own logo and artwork. Heroic can add each game you install to Steam too. |
| **Battle.net**, **EA app**, **Ubisoft Connect**, **Epic Games Launcher**, **Amazon Games**, **Rockstar Games Launcher** | Windows apps: Deckhand downloads the store's official installer from its own site and installs it like any setup file — its own Windows setup (prefix), a Steam shortcut, and listed under Installed programs. If the store opens by itself when the installer finishes, close it (or pick **Installer is done — continue**). The downloaded installer is deleted afterwards. |

Picking a Linux store again offers to uninstall it (from the whole Deck; its settings and sign-ins stay in
`~/.var/app`), or only to remove it from Steam. Uninstalling a Windows store also deletes the games installed inside it. Games whose anti-cheat blocks Linux won't
run, whichever store they come from. GOG's offline installers don't need a store at all: install them from **Install**
like any setup file.

On Games, Game streaming and Tools, **X** searches the list by name as you type and **B** closes the search and lists
everything again; a heading stays while one of its entries matches, and a search that finds nothing says so, and how many
entries are hidden.

## Game streaming

Home → **Game streaming** (or ☰ Menu) adds streaming services to your Steam library, each with its own logo and artwork:

| Service | How it runs |
| :--- | :--- |
| Xbox Cloud Gaming, GeForce NOW, Amazon Luna, Boosteroid | Full screen in Google Chrome (or Microsoft Edge, if you have it), controller enabled |
| Moonlight (stream from your gaming PC), chiaki-ng (PlayStation Remote Play), Greenlight (your own Xbox, or Xbox Cloud, in an open-source app) | Their own apps |

**Better xCloud** (optional, for Xbox Cloud Gaming): a free add-on ([redphx/better-xcloud](https://github.com/redphx/better-xcloud))
for a sharper picture, stream stats, Xbox remote play and mouse & keyboard. Choose **Add with Better xCloud**, or turn it on/off
later by picking Xbox Cloud Gaming again. It runs in Chromium (Google Chrome no longer lets it be loaded this way), is
installed without Tampermonkey, and **stays current on its own**: each time you start Xbox Cloud Gaming (and when
Deckhand opens), at most every six hours, it looks for a newer release *before* the browser starts, so that very launch
already has it. What it downloads must be Better xCloud, must be newer than what you have, and may only ask to run on
xbox.com; anything else is refused and you stay on what works. The previous version is kept, and the Xbox entry shows the
version and when it was last checked, with an **Update Better xCloud now** button (or
`deckhand --update-better-xcloud --force`).

Each service says what it opens in, and **What they open in** at the end of the page lists the browsers (and Better
xCloud) that are on the Deck, with their version, to update or uninstall them. Whatever a service
needs is installed from Flathub the way Discover does it (system-wide, no password needed on
SteamOS), so it shows up in Discover and Discover keeps it up to date. Sign in the first time you
open it; leave with STEAM → Exit game. In Desktop Mode they open as a normal maximized window instead, with a
close button. Press STEAM + X there for the on-screen keyboard (Deckhand starts Steam in the background if it
isn't running, since the keyboard is Steam's). Picking a service again offers to uninstall
its app (Moonlight, Chiaki…), or to remove a cloud service, with its browser if you say so and no other service uses it.

## Sister app: Arcadia

Deckhand and [Arcadia](https://github.com/PossiblyPengu/arcadia) are a pair for getting started on a Steam Deck.
Deckhand does Windows programs and games, game stores, streaming and Deck add-ons; Arcadia does retro games (ROMs,
emulators, BIOS files and emulator saves). Each installs the other: Arcadia is first in Deckhand's **Games**, and
Arcadia's Setup screen has a "Windows games and stores" step that installs or opens Deckhand.

In Games, Arcadia, Nexus Launcher and Solstice work like this:

| | How |
| :--- | :--- |
| **Arcadia** (github.com/PossiblyPengu/arcadia) | Deckhand's sister app, for retro games: consoles and games on a controller-first launcher, with its own Setup screen that sorts ROMs, installs emulators, checks BIOS files and syncs saves. Downloads the Steam Deck AppImage from Arcadia's latest GitHub release into `~/Applications`, checks it against GitHub's checksum, and adds it to Steam (with artwork) and the app menu. An Arcadia already in Steam gets no second shortcut. Picking it again opens, updates or uninstalls it; uninstalling keeps your games and Arcadia's settings in `~/Arcadia`. |
| **Nexus Launcher** (Xbox PC games, built on [Xodus](https://github.com/xodus-gaming/xodus)) | Plays your Xbox and Game Pass PC games on the Deck. **Unofficial and experimental:** it isn't made or supported by Microsoft, some games run badly or not at all, and you need a Microsoft account and a licence for each game. Downloads the newest AppImage from [its GitHub releases](https://github.com/domsvoboda/nexus-launcher/releases) into `~/Applications`, checks it against the release's SHA-512 file, and adds it to Steam (with artwork) and the app menu. A copy installed by Nexus's own installer is found and updated where it is, and a shortcut Nexus or you already made gets no second one. Afterwards open it, install the **Nexus Runtime** in its Settings and sign in (a mouse or the touchscreen helps; its browser sign-in option needs Google Chrome). |
| **Solstice** (github.com/PossiblyPengu/Solstice) | Streams your gaming PC's games to the Deck: it drives the official Moonlight and Sunshine engines, with your library, stream quality presets and a Windows host in one app. Downloads the newest Linux AppImage from [its GitHub releases](https://github.com/PossiblyPengu/Solstice/releases) into `~/Applications`, checks it against its release's checksum, and adds it to Steam (with artwork) and the app menu. Install Solstice on the PC too (the Windows installer is in the same releases) to host your games. A Solstice you added to Steam yourself gets no second shortcut. Picking it again opens, updates or uninstalls it; uninstalling keeps your saved PCs, settings and presets in `~/.config/Solstice`. |

## Tools

The **Tools** section installs what helps games run (**Make games run**: GE-Proton, ProtonUp-Qt, Protontricks, Bottles),
**Deck tools** (Decky Loader, Flatseal, Ludusavi) and **Apps** (Discord), from their official sources. Each shows
whether it's already installed:

| Add-on | How |
| :--- | :--- |
| **Decky Loader** (decky.xyz) | Runs Decky's own installer from github.com/SteamDeckHomebrew, with its questions asked on Deckhand's own screens, so it works in **Game Mode** as well as on the desktop. You type your admin password (or agree to the temporary one Decky's installer offers when none is set); you can install, install the prerelease, update, uninstall, or wipe it. The password is checked first, never logged, and wiped when the install ends. If Decky ever changes its installer in a way Deckhand doesn't recognise, nothing is run: on the desktop Decky's own windows open instead, in Game Mode Deckhand asks you to update. |
| **GE-Proton** | Proton with extra fixes. Downloads the newest release from its GitHub releases, checks it against its checksum and puts it with Steam's compatibility tools. Deckhand uses it for new installs straight away; for a Steam game, restart Steam and pick it under ⚙ → Properties → Compatibility. Picking it again updates it. |
| **Lutris** (in Games), **Bottles**, **Discord** | From Flathub (kept up to date by Discover), and added to Steam so you can open them in Game Mode. |
| **ProtonUp-Qt**, **Protontricks**, **Ludusavi**, **Flatseal** | Desktop tools: from Flathub (kept up to date by Discover). Installed in Game Mode they are added to Steam too, so you can open them there; installed on the desktop they go in the app menu. |

An app from
Flathub can be opened, added to or removed from Steam, or uninstalled by picking it again.

An add-on Deckhand downloaded or updated says when it was last updated on Games, Game streaming and Tools (e.g.
“Updated 2 days ago”), kept in Deckhand's state; add-ons set up before this show no date until they are updated again.

**Already set up?** Deckhand recognises streaming services and game stores you added to Steam yourself (or with a guide or
another tool), store apps you installed from their setup files with Deckhand, copies of Moonlight, chiaki-ng or Heroic that
aren't from Flathub (AppImages, commands), and NVIDIA's GeForce NOW app. It won't add a second shortcut unless you ask.
When you pick a setup file, it also warns if your Steam library already has a program by that name.

## Install (Steam Deck)

1. Switch to **Desktop Mode** (hold Power → Switch to Desktop)
2. Open **Konsole** and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/PossiblyPengu/deckhand/main/get.sh | bash
```

No pip, pacman, or developer mode needed. The script downloads the prebuilt binary and checks its checksum.
To get the whole suite in one go, add Arcadia (retro games) too: `curl -fsSL …/get.sh | bash -s -- --with-arcadia`.

- **Deckhand puts itself in Steam the first time you open it**, so it is already there in Game Mode (while Steam is running it is handed to Steam, and may show up only after a Steam restart). It does this once: if you remove it later, it isn't added again. To add it by hand: **☰ Menu → Add Deckhand to Steam**. To turn the automatic step off, start it with `DECKHAND_NO_AUTO_STEAM=1`.
- **What you have, and what's newest:** the line across the top of the home screen says how everything stands: “3 updates ready” with what goes from which version to which (**Update all** is beside it), or “Everything is up to date”. Choosing it opens **Updates**: every app Deckhand looks after, with the version **On this Deck** beside the **Newest** one, grouped into what is ready to update, what is up to date and what updates itself (Windows stores, Better xCloud). What couldn't be looked up says so; it is never called up to date. **Check again** (**Y**) asks anew, and the page does so by itself when the last check is over an hour old. The same versions are on the rows of Games, Game streaming, Tools and Installed (for a Windows program, the version its .exe carries), and at the top of each app's own dialog.
- **Updates are built in:** **Update all** (**X** on the Updates page) updates Deckhand, Arcadia, Nexus Launcher, Solstice, GE-Proton and the Flathub apps Deckhand installs one after another, with a row for each saying how far it is; Deckhand comes last and restarts once, when they are all done. If one fails, the rest still get theirs and its row says why. Choose one app to update only that. Downloads are checked against their checksum where one is published; Flathub apps are updated by Flatpak, as Discover does it. Decky Loader opens its own dialog under Tools, since its installer needs your admin password. Or run `deckhand --update` in Konsole for Deckhand itself.
- **Update notifications, in Game Mode too:** every few hours (and a few minutes after you sign in) Deckhand checks in the background for new versions of itself and of everything above, even when it isn't open. A new Deckhand, Arcadia, Nexus Launcher, Solstice, Decky Loader or GE-Proton comes up as a notification: Steam shows it as a toast in Game Mode, KDE in Desktop Mode, once per version. (Flathub apps get small updates all the time: those only show in Deckhand.) It's a systemd user timer (`deckhand-updates.timer`) that runs `deckhand --check-updates`; turn it off with **☰ Menu → Turn off notifications**.
- In Desktop Mode you can also right-click any setup `.exe` → **Open With → Deckhand**.
- If a program shows "Sent to Steam" but isn't in your library, restart Steam (STEAM button → Power → Restart Steam).

## Where things go

Everything Deckhand keeps is in `~/.local/share/deckhand`.


| What | Where |
| :--- | :--- |
| Installed programs (one prefix each) | `~/.local/share/deckhand/prefixes/<name>/pfx/drive_c` |
| Launch scripts used by Steam | `~/.local/share/deckhand/launchers/` |
| Downloads while they're used (store installers, runtimes) | `~/.local/share/deckhand/downloads/` |
| Save backups (`<program>/<date>.zip`) | `~/.local/share/deckhand/save-backups/` |
| Install logs, and each program's last launch (`<name>-launch.log`) | `~/.local/share/deckhand/logs/` |
| Backup of your Steam shortcuts | `…/userdata/<id>/config/shortcuts.vdf.deckhand-bak` |

**Installed programs** (Home → Installed programs, or the Installed section) shows each program's size, the Proton it
runs with and whether it's still in Steam. It lists everything Deckhand set up — programs, streaming services, game
stores and add-ons — to remove them or add them back to Steam. **X** searches the list by name as you type, and **B**
closes the search and lists everything again; a search that finds nothing says so, and how many entries are hidden. **Y**
changes the order — newest first, by name (A to Z) or by size (largest first, anything not counted yet last). The line
under the title says which order is shown, how many entries are listed and how much room they take in all (only the
entries a search shows, with “…” until the sizes are counted). Pick one to:

- **Fix it:** if it won't start, or says a file is missing (MSVCP140.dll, d3dx9_43.dll, a .NET version…), install
  what it needs into its own Windows setup: the Visual C++ runtimes, the .NET version it was built on (read from its
  own files), or DirectX 9's extra files. Deckhand downloads Microsoft's installers and runs them silently with the
  program's Proton; what happened goes to `logs/<name>-fix.log`.
- **Proton version:** run the program with another Proton installed on the Deck (GE-Proton, Experimental, an
  older one); its launcher is rewritten and the line under its name shows the new Proton straight away. A newer one
  usually works better.
- **Back up saves** / **Restore saves:** games keep their saves in the Windows user's folders (Documents, Saved Games,
  AppData), inside the program's Windows setup. A backup zips those (without caches) into `save-backups/`; the five
  newest per program are kept. When you install a program again, the last screen offers its saves back. A program that
  has save backups shows how many there are, the newest one's age and the room they take — e.g. “3 save backups ·
  newest 2 days ago · 48 MB” — on its row in Installed programs (in every order and while searching) and on its sheet;
  the row line follows **Back up saves**, **Restore saves**, **Delete older save backups** and the uninstall that backs
  up first straight away; a program with none shows no line.
- **Delete installer (size):** when the setup file it was installed from is still on the Deck (and any `.bin` parts
  beside it), delete it after confirming — the program stays installed, and Deckhand says how much room it freed.
- **Uninstall:** deletes its Windows folder (including saves kept inside it, so it offers to back them up first), its
  folder on D: if it was installed there, and its Steam shortcut, icon and artwork. If it's running, it's closed first.
  Files that can't be deleted are named, and the program stays listed to try again. While Steam is running (always, in
  Game Mode) the shortcut stays until Steam is next closed: Deckhand removes it then, by itself, or remove it in Steam
  (⚙ → Manage → Remove non-Steam game).
- **Pin to top** / **Unpin:** a pinned program stays first, A to Z, in every order and while a search filters,
  with a pin marker on its row; the rest follow the chosen order, and the pins are remembered between visits.
  Uninstalling a pinned program forgets its pin.

A program that isn't in Steam (you removed it, or Steam dropped it) shows "Not in Steam" and offers **Add to
Steam** — or uninstall to free the space.

Everything Deckhand installs can be uninstalled from Deckhand, and **Uninstall** always means the app itself, not only
its Steam shortcut: every copy of a Flathub app (system-wide, for you, on an SD card, a beta), or the AppImage of
Arcadia, Nexus Launcher and Solstice. If that fails, its Steam shortcut stays and Deckhand says why. Apps without a
shortcut (Desktop Mode tools, or one you removed from Steam) are listed here too. A browser Deckhand installed that no
service uses any more is listed as **Not used**; one you installed yourself isn't listed.
GE-Proton is uninstalled from **Tools → GE-Proton**. **☰ Menu → Uninstall Deckhand** removes Deckhand itself (the
app, its menu entry, its update check and its Steam shortcut); what you installed with it stays and keeps working from
Steam, so uninstall those first if they should go too.

**Back up all saves:** ☰ Menu → **Back up all saves** backs up each installed program that has saves, one after
another in the background, showing which program it is on. Each gets the same backup as its own **Back up saves** (the
five newest are kept); programs with nothing to save are skipped. At the end it says how many programs were backed up
and how much room the new backups take. It appears whenever any installed program has saves, and not while a backup
is already running.

**SteamGridDB art:** ☰ Menu → **SteamGridDB art** uses library art made by the community on
[SteamGridDB](https://www.steamgriddb.com) instead of Deckhand's own, for everything Deckhand adds to Steam. It needs
your free SteamGridDB API key (sign in there, then Preferences → API), entered once. Only a match that shares a word
with the program's name is used, and what SteamGridDB doesn't have keeps Deckhand's art. Art you added yourself is
never replaced.

**Deckhand, Arcadia and Solstice art:** their own Steam shortcuts get their own library art — portrait and wide
capsules, hero banner and logo — painted in each app's colours (Deckhand's graphite "d." with the coral full stop,
Arcadia's pastel mark, Solstice's night-blue sky with its gold sun half and silver crescent moon), rather than the
generated art other programs use. Deckhand re-applies the art once after each update (adding its own shortcut back if it
was removed) and whenever Arcadia or Solstice is set up or updated, replacing only images Deckhand wrote itself; art you
or SteamGridDB added is never replaced.

**Refresh app art:** ☰ Menu → **Refresh app art** writes Deckhand's, Arcadia's and Solstice's own art again when it has
gone missing or been replaced, for every Steam user — replacing only images Deckhand wrote itself, never art you or
SteamGridDB added, and adding no shortcut. It says how many images it refreshed, or that the art is already up to
date. It appears whenever Deckhand, Arcadia or Solstice has a Steam shortcut, and choosing ☰ Menu → **Add Deckhand to
Steam** when Deckhand is already in Steam refreshes its art too.

**Free up space:** ☰ Menu → **Free up space** finds what uninstalled Steam games left behind in every library: shader
caches (safe to delete: Steam builds them again) and Windows setups (compatdata, which can hold the saves of games
without Steam Cloud, so they're only deleted if you choose "Delete all of it"), plus Deckhand's leftover downloads. A
game that any library lists counts as installed, including games on an SD card that isn't in right now; non-Steam
shortcuts' folders are always kept. It also counts Deckhand's save backups: when a program has more than one backup,
**Delete older save backups** removes all but the newest of each — its choice says how many files that is and how much
room they take, e.g. “Delete older save backups (2 files · 4 MB)” — and afterwards says how many files and how much
room it freed, so every program can still be restored; a program with a single backup is never counted or touched, and
the saves games keep in their own folders are never touched either.

**Duplicate shortcuts:** ☰ Menu → **Remove duplicate shortcuts** keeps one of each and removes the extra copies
(of any non-Steam shortcut, not just Deckhand's). Steam must be closed for this: in Desktop Mode, exit Steam
(Steam menu → Exit), then open Deckhand from the app menu. A backup is saved as `shortcuts.vdf.before-dedupe`.

## Command line

```bash
deckhand                             # open the app
deckhand ~/Downloads/setup.exe       # open and offer to install that file
deckhand --update                    # update Deckhand itself
deckhand --add-arcadia               # download Arcadia, the sister app, and add it to Steam
```

## Develop

```bash
pip install -r requirements.txt         # just PyQt6
python3 -m deckhand                 # run from source
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -t .
./deckhand/build_onefile.sh         # → dist/deckhand-linux-x86_64 (one file: a launcher with the app attached)
```

The tests use a fake Proton and fake Steam install, so they run anywhere, including CI. On minimal Linux images PyQt6 needs
`libegl1 libgl1 libglib2.0-0 libxkbcommon0 libdbus-1-3`. `DECKHAND_NO_GAMEPAD=1` turns off controller input;
`DECKHAND_FULLSCREEN=1` forces full screen outside Game Mode.

**Releasing** works the same way as Arcadia's: change the version in `VERSION`, write what changed in
`RELEASE_NOTES.md`, and push to `main`. The Release workflow tests and builds every push to `main` (the build is in
the run's Artifacts), and when `v<version>` isn't released yet it publishes it, with the app and its checksum and those
notes. `get.sh` installs the latest release and Deckhand updates itself from it. It can also be run from the Actions
tab, to only build.
`DECKHAND_UPDATE_BASE=<url of a folder with deckhand.json>` points the updater elsewhere for testing.
