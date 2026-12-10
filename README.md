# trawl

trawl is an OSINT workbench for Windows, macOS and Linux. It does no lookups of its own. It
runs well-known open-source OSINT tools for you, merges what they find, and links every
relevant site from the [OSINT Framework](https://osintframework.com). Everything it uses is
credited below, in every report, and in `trawl credits`.

You collect what you know about one person, company or thing (a **subject**): names, emails,
usernames, phone numbers, domains, a city, a photo. trawl runs every tool that can use each
fact, then helps you work out which results are really about them.

## Install

trawl needs nothing preinstalled. The installer sets up [uv](https://docs.astral.sh/uv/) and a
private Python, then trawl.

trawl isn't published to a package index yet, so point the installer at a copy of this
repository with `TRAWL_SOURCE`: a git URL such as `git+https://github.com/<owner>/trawl`, or a
local folder.

**Windows (PowerShell)**

```powershell
$env:TRAWL_SOURCE = "git+https://github.com/<owner>/trawl"
irm https://raw.githubusercontent.com/<owner>/trawl/main/install/install.ps1 | iex
```

**macOS / Linux**

```sh
TRAWL_SOURCE="git+https://github.com/<owner>/trawl" sh -c "$(curl -LsSf https://raw.githubusercontent.com/<owner>/trawl/main/install/install.sh)"
```

If you already use uv or pipx: `uv tool install git+https://github.com/<owner>/trawl` or
`pipx install git+https://github.com/<owner>/trawl`. Note: the `trawl` package on PyPI is an
unrelated project.

Open a new terminal afterwards. The OSINT tools themselves are installed the first time a
fact needs them (trawl asks first), each in its own folder, so they never touch the rest of
your system. `trawl tools install all` installs them up front.

## Quick start

```sh
trawl                       # open the workspace (terminal UI)
trawl tui --web             # the same workspace in your browser (this computer only)
trawl torvalds              # one-off: run everything that fits, write a report
trawl links j@example.com   # just the OSINT Framework sites for a value
trawl tools list            # installed tools, versions, licenses
trawl credits               # who made everything trawl uses
```

In the workspace: `a` adds a fact, `y` / `n` mark a finding as them / not them, `u` undoes,
`f` changes the filter, `o` opens a link, `t` turns Active mode on or off, `esc` goes back.

Each subject is a folder (in `Documents/trawl` by default, change it with
`trawl config set cases_dir <folder>`). It holds `subject.json`, the raw output of every tool
run, and `report.html`, `report.md` and `report.json`, which update as you work.

## Is it the right person?

trawl can't tell you that for certain, and it never claims to. A shared username proves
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

By default trawl only runs checks that don't touch the target's own systems. Some tools have
extra modes (theHarvester's DNS brute force, Holehe's password-recovery checks, dnstwist's
banner grabs) that contact the target directly, and the target may notice. Those run only when
you turn **Active mode** on for a subject (`t`, with a confirmation) or pass `--active` to a
one-off run.

## Proxy and Tor

```sh
trawl config set proxy socks5://127.0.0.1:9050   # Tor, or any http/https/socks5 proxy
trawl --proxy http://127.0.0.1:8080 torvalds     # just this run
```

trawl fails closed: while a proxy is set, a tool that can't send all of its traffic through it
is **skipped**, never run from your own connection. `trawl tools list` shows how each tool
handles proxies.

## API keys

Some tools do more with API keys. They're stored in your system's credential store, never in
files or reports: `trawl config set <name>_key <value>`. Nothing that costs money runs
without a key you set.

## Use it responsibly

OSINT tools can find a lot about real people. Laws on collecting and using personal data vary
by country, and you're responsible for how you use what trawl finds. Treat every result as a
lead to verify, not a fact, and don't use it to harass, stalk or expose anyone.

trawl doesn't include tools that download or redistribute leaked credential dumps.

## Credits

trawl is glue. The real work is done by these projects and their authors.

### Tools trawl runs

Each tool is downloaded from its official source at a pinned, tested version, and run as a
separate program. Its code is never copied into trawl, and each keeps its own license.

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
[OSINT Framework](https://github.com/lockfale/OSINT-Framework) by lockfale (MIT). trawl
bundles a copy for offline use and refreshes it from upstream weekly.

### Sites

trawl also links sites that accept a search directly in their address (for example
`https://github.com/<username>`). Each belongs to its operator, and their terms apply.
`trawl credits` lists every one.

### Built with

[uv](https://github.com/astral-sh/uv), [Textual](https://github.com/Textualize/textual) and
[textual-serve](https://github.com/Textualize/textual-serve), [Rich](https://github.com/Textualize/rich),
[Typer](https://github.com/fastapi/typer), [httpx](https://github.com/encode/httpx),
[phonenumbers](https://github.com/daviddrysdale/python-phonenumbers),
[tldextract](https://github.com/john-kurkowski/tldextract), [keyring](https://github.com/jaraco/keyring),
[platformdirs](https://github.com/tox-dev/platformdirs), [Jinja](https://github.com/pallets/jinja).

## License

trawl's own code is licensed under the Apache License 2.0 (see [LICENSE](LICENSE) and [NOTICE](NOTICE)). The tools it runs keep their own
licenses, listed above.
