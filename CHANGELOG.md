# Changelog

## 0.1.1 - 2026-12-10

- Delete subjects: press d on the subject list, or run `sn00p subject delete`. It asks first and moves the folder to the trash.
- The theme you pick with ^p is remembered between sessions (`sn00p config set theme <name>` also works).
- Shorter install commands: `irm https://sn00p.harshs.dev/install.ps1 | iex` and `curl -LsSf https://sn00p.harshs.dev/install.sh | sh`.

## 0.1.0 - 2026-12-10

- First release, for Windows, macOS and Linux.
- Runs eight open-source tools: Sherlock, Maigret, Holehe, PhoneInfoga, theHarvester, subfinder, dnstwist and ExifTool.
- Terminal workspace: enter what you know about a subject, see every result with the reason it might be them, mark results y / n.
- Profile tab: everything you've confirmed about a subject in one place, with where each piece came from and what doesn't agree. Reports open with it too.
- Live progress while tools run, colours for each tool's state, and arrow keys to move between panes.
- Press w to open the same workspace in your browser (this computer only).
- Leads (new emails, usernames, phone numbers, websites) wait for your OK before anything runs on them.
- Links to every relevant site from the OSINT Framework, refreshed weekly, with an offline copy.
- Reports in HTML, Markdown and JSON, with full credits.
- Passive checks by default; active mode is opt-in per subject.
- Proxy and Tor support that fails closed.
- `sn00p subject` commands with JSON output for scripts and AI agents, documented in AGENTS.md.
- `sn00p update`, plus a once-a-day notice when a newer release is out (skipped when a proxy is set).
- One-line installers that need no Python and install the latest release.
