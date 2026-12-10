# sn00p

sn00p is an OSINT workbench for Windows, macOS and Linux ([greenkeewi.github.io/sn00p](https://greenkeewi.github.io/sn00p/)). It does no lookups of its own. It
runs well-known open-source OSINT tools for you, merges what they find, and links every
relevant site from the [OSINT Framework](https://osintframework.com). Everything it uses is
credited below, in every report, and in `sn00p credits`.

You collect what you know about one person, company or thing (a **subject**): names, emails,
usernames, phone numbers, domains, a city, a photo. sn00p runs every tool that can use each
fact, then helps you work out which results are really about them.

![The sn00p workspace: facts and tool runs on top, findings below with why each might be the subject](docs/images/tui.png)

<sub>The workspace with a demo subject. Regenerate with `python scripts/tui_screenshot.py OUT_DIR`.</sub>

## Install

sn00p needs nothing preinstalled. The installer sets up [uv](https://docs.astral.sh/uv/) and a
private Python, then sn00p.

The installer uses the latest GitHub release tag. It prints a note and uses `main` when
the release check is unavailable. Set `SN00P_SOURCE` to a git URL or folder path to
choose a different source.

**Windows (PowerShell)**

```powershell
irm https://raw.githubusercontent.com/GreenKeewi/sn00p/main/install/install.ps1 | iex
```

**macOS / Linux**

```sh
curl -LsSf https://raw.githubusercontent.com/GreenKeewi/sn00p/main/install/install.sh | sh
```

If you already use uv or pipx: `uv tool install git+https://github.com/GreenKeewi/sn00p` or
`pipx install git+https://github.com/GreenKeewi/sn00p`.

Open a new terminal afterwards. The OSINT tools themselves are installed the first time a
fact needs them (sn00p asks first), each in its own folder, so they never touch the rest of
your system. `sn00p tools install all` installs them up front.

## Update

Run `sn00p update --check` to see the latest release and compare installed tools with
your current version's pins. Run `sn00p update` to upgrade a uv tool installation and
review any tools whose pins changed. Use `--yes` to accept those tool reinstalls.
On Windows, the release installer continues after the current sn00p process exits.

An explicit release check uses the configured proxy. Release installation is skipped while
a proxy is set. Use `sn00p config set update_check off` to turn off daily update notices.

## Quick start

```sh
sn00p                       # open the workspace (terminal UI)
sn00p tui --web             # the same workspace in your browser (this computer only)
sn00p torvalds              # one-off: run everything that fits, write a report
sn00p links j@example.com   # just the OSINT Framework sites for a value
sn00p tools list            # installed tools, versions, licenses
sn00p credits               # who made everything sn00p uses
```

In the workspace: `a` adds a fact, `y` / `n` mark a finding as them / not them, `u` undoes,
`f` changes the filter, `o` opens a link, `t` turns Active mode on or off, `esc` goes back.

Each subject is a folder (in `Documents/sn00p` by default, change it with
`sn00p config set cases_dir <folder>`). It holds `subject.json`, the raw output of every tool
run, and `report.html`, `report.md` and `report.json`, which update as you work.

Use `sn00p subject --help` for scripting and agent workflows. The [agent guide](AGENTS.md)
documents the commands, JSON output, and subject files.

## Is it the right person?

sn00p can't tell you that for certain, and it never claims to. A shared username proves
nothing. Instead, each finding is checked against your *other* facts and shows why:

- **●●● strong**: for example, the profile shows the name and city you entered, or one of
  your known emails.
- **●●○ possible**: one thing matches.
- **●○○ unverified**: it only shares the username (or only came from one fact).

Only you mark something as "it's them". Findings you mark "not them" drop out of the report,
never count as evidence, and never produce leads.

**Leads** are new emails, usernames, phone numbers and websites found in results. They wait
in the Leads tab; nothing runs on a lead until you add it.

Subdomains, IP addresses, lookalike domains and search links are kept apart as
**infrastructure**. They're counted and listed (in full in `report.json`), but not scored.

## Passive and active

By default sn00p only runs checks that don't touch the target's own systems. Some tools have
extra modes (theHarvester's DNS brute force, Holehe's password-recovery checks, dnstwist's
banner grabs) that contact the target directly, and the target may notice. Those run only when
you turn **Active mode** on for a subject (`t`, with a confirmation) or pass `--active` to a
one-off run.

## Proxy and Tor

```sh
sn00p config set proxy socks5://127.0.0.1:9050   # Tor, or any http/https/socks5 proxy
sn00p --proxy http://127.0.0.1:8080 torvalds     # just this run
```

sn00p fails closed: while a proxy is set, a tool that can't send all of its traffic through it
is **skipped**, never run from your own connection. `sn00p tools list` shows how each tool
handles proxies.

## API keys

Some tools do more with API keys. They're stored in your system's credential store, never in
files or reports: `sn00p config set <name>_key <value>`. Nothing that costs money runs
without a key you set.

## Use it responsibly

OSINT tools can find a lot about real people. Laws on collecting and using personal data vary
by country, and you're responsible for how you use what sn00p finds. Treat every result as a
lead to verify, not a fact, and don't use it to harass, stalk or expose anyone.

sn00p doesn't include tools that download or redistribute leaked credential dumps.

## Credits

sn00p is glue. The real work is done by these projects and their authors.

### Tools sn00p runs

Each tool is downloaded from its official source at a pinned, tested version, and run as a
separate program. Its code is never copied into sn00p, and each keeps its own license.

| Tool | Author | License | Version | Takes | Maintained | Proxy | Platforms |
|---|---|---|---|---|---|---|---|
| [dnstwist](https://github.com/elceef/dnstwist) | Marcin Ulikowski | Apache-2.0 | 20250130 | domain | yes | none | windows, macos, linux |
| [exiftool](https://github.com/exiftool/exiftool) | Phil Harvey | Artistic-1.0-Perl OR GPL-1.0-or-later | 13.67 | file | yes | none | windows, macos, linux |
| [holehe](https://github.com/megadose/holehe) | megadose | GPL-3.0 | 1.61 | email | no | env | windows, macos, linux |
| [maigret](https://github.com/soxoj/maigret) | Soxoj | MIT | 0.6.7 | username | yes | none | windows, macos, linux |
| [phoneinfoga](https://github.com/sundowndev/phoneinfoga) | sundowndev | GPL-3.0 | 2.11.0 | phone | no | env | windows, macos, linux |
| [sherlock](https://github.com/sherlock-project/sherlock) | Siddharth Dushantha and the Sherlock Project | MIT | 0.16.2 | username | yes | env | windows, macos, linux |
| [subfinder](https://github.com/projectdiscovery/subfinder) | ProjectDiscovery | MIT | 2.17.0 | domain | yes | flag | windows, macos, linux |
| [theHarvester](https://github.com/laramies/theHarvester) | Christian Martorella, Jay Townsend, Matthew Brown | GPL-2.0-only | 4.11.1 | domain | yes | none | windows, macos, linux |

"Proxy" is how the tool can be proxied: `flag` (its own option), `env` (standard proxy
variables) or `none` (skipped while a proxy is set).

### The site catalogue

The list of sites in the Links tab and in reports comes from the
[OSINT Framework](https://github.com/lockfale/OSINT-Framework) by lockfale (MIT). sn00p
bundles a copy for offline use and refreshes it from upstream weekly.

### Sites

sn00p also links sites that accept a search directly in their address (for example
`https://github.com/<username>`). Each belongs to its operator, and their terms apply.
`sn00p credits` lists every one.

### Built with

[uv](https://github.com/astral-sh/uv), [Textual](https://github.com/Textualize/textual) and
[textual-serve](https://github.com/Textualize/textual-serve), [Rich](https://github.com/Textualize/rich),
[Typer](https://github.com/fastapi/typer), [httpx](https://github.com/encode/httpx),
[phonenumbers](https://github.com/daviddrysdale/python-phonenumbers),
[tldextract](https://github.com/john-kurkowski/tldextract), [keyring](https://github.com/jaraco/keyring),
[platformdirs](https://github.com/tox-dev/platformdirs), [Jinja](https://github.com/pallets/jinja).

## License

sn00p's own code is licensed under the Apache License 2.0 (see [LICENSE](LICENSE) and [NOTICE](NOTICE)). The tools it runs keep their own
licenses, listed above.
