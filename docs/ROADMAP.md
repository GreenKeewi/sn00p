# Roadmap

Planned work, not built yet. Each item says what it's for, how it should feel, and what's
still open. Newest requests first.

## Workspace (TUI)

### Arrow-key navigation between panes
- **Now:** arrow keys move inside a table; Tab / Shift+Tab move between panes (Facts,
  Tools, the tabs below).
- **Want:** arrows also cross pane edges, as in a file manager. Up from the top row of
  Findings goes to the tab bar; Left/Right on the tab bar switches tabs; Up from the tabs
  goes to Facts; Right from Facts goes to Tools. Tab keeps working.
- **Watch for:** arrows inside text inputs (the add-fact dialog) must still edit text.
  Show the focused pane clearly, because people who arrow around lose track of where they are.

### Colours for tool states
- **Want:** running = accent colour with a spinner, done = green, skipped / unavailable =
  dim, failed = red, timed out = amber, not installed = amber with the "press i" note.
  Each state still has its word and symbol (✓ – ✗ …), so it works without colour and in
  the plain-text reports.
- **Rule:** one colour per meaning, used the same way in the Tools pane, the status bar
  and the CLI.

### Progress while tools run
- **Want:** a one-line bar under the top bar while anything runs, for example
  `running 2 of 5 · maigret 1:42 · sherlock 0:58 ░░░░▓▓▓▓▓▓`, plus per-row elapsed time in
  the Tools pane. Most tools can't report their own progress, so show elapsed time
  against the tool's timeout, never a fake percentage.
- **Also:** findings appear as each tool finishes (already true), with a short "+12 from
  sherlock" notice, so long runs feel alive. When everything's done the bar says so, then
  hides.

### Richer subject profile
- **Want:** a Profile tab that pulls together what's been confirmed: names, usernames,
  emails, phones, locations, websites, profile photos, account creation dates. Built only
  from facts and findings marked "it's them", with each item linked to the finding it
  came from.
- **Also:** a timeline from dates found (account created, posts) and a list of
  contradictions (two different cities from confirmed accounts) to review.
- **Reports:** the profile becomes the first section of report.html / .md.
- **Rule:** nothing unconfirmed shows up as if it were a fact.

### Open the web UI from the TUI
- **Want:** a key (for example `w`) that starts the same workspace in the browser
  (`sn00p tui --web`) on this computer, opens it, and shows the address in the TUI.
  The same token and local-only rules as today apply.
- **Open question:** whether the terminal and browser sessions share one process
  (live sync) or the browser opens its own copy of the subject. One process is
  nicer; two is simpler. Subject files already lock, so two copies are safe either way.

## Updates

- **Now:** run the installer again. It sees sn00p is installed and upgrades it from the
  GitHub repo (the latest `main`). Each sn00p version pins the tool versions it was tested
  with, so tools only change when sn00p does. The OSINT Framework site list refreshes on
  its own every 7 days. Nothing tells you an update exists.
- **Want:**
  1. Tagged releases (v0.1.0, v0.2.0…) with notes, so installs and upgrades follow
     releases and not every commit on `main`.
  2. `sn00p update`, which upgrades sn00p, then offers to move installed tools to the
     newly pinned versions.
  3. A quiet note in the TUI's top bar and after CLI runs when a newer release exists,
     checked at most once a day, skipped while a proxy is set or when switched off in
     config.
- **Watch for:** tool upgrades can change output formats; the parser tests and the live
  smoke job have to pass before a release pins a new tool version.

## For AI agents

- **Want:** a guide (`AGENTS.md`, linked from the README) so coding and research
  agents can drive sn00p without a TUI:
  - the non-interactive commands, with `--json` output and exit codes
  - the subject folder layout and the `subject.json` / `report.json` schema
  - how to add facts, run tools, set verdicts and read leads from the command line
    (adds `sn00p subject …` commands where the TUI is the only way today)
  - the rules agents must keep: passive by default, never follow leads without the
    user's OK, respect fail-closed proxies, credit sources
- **Maybe later:** a small MCP server over the same commands.
