# Changelog

## Unreleased

- Manage saved subjects, facts, verdicts, leads, and reports with `sn00p subject` and JSON output.
- Added an agent guide for the command and subject file formats.
- Added `sn00p update` to install the latest release and review changed tool pins.
- Show a daily update notice after one-off runs when a newer release is available.
- Build tagged releases with notes, source distributions, and wheels. Installers now follow release tags.

## 0.1.0 - 2026-12-10

- First release, for Windows, macOS and Linux.
- Runs eight open-source tools: Sherlock, Maigret, Holehe, PhoneInfoga, theHarvester, subfinder, dnstwist and ExifTool.
- Terminal workspace: enter what you know about a subject, see every result with the reason it might be them, mark results y / n.
- Leads (new emails, usernames, phone numbers, websites) wait for your OK before anything runs on them.
- Links to every relevant site from the OSINT Framework, refreshed weekly, with an offline copy.
- Reports in HTML, Markdown and JSON, with full credits.
- Passive checks by default; active mode is opt-in per subject.
- Proxy and Tor support that fails closed.
- One-line installers that need no Python.
