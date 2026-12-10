# trawl — OSINT launcher + orchestrator CLI

Date: 2026-12-09 · Status: draft for approval · Working name `trawl` (rename freely)

## Intent

One cross-platform command (Windows, macOS, Linux) that takes any target and fans it
out to **existing** open-source OSINT tools and to the sites catalogued by
osintframework.com. It does no lookups of its own. It runs the open-source tools,
merges their results into one report, and lists every relevant OSINT Framework
site, with the target filled in where the site supports it. Every tool and site
gets visible credit.

Audience: anyone (security folks, CTF players, journalists, people checking their own
exposure). Any target type.

## Goals

1. `trawl <target>` auto-detects the target type and runs everything relevant.
2. **Orchestrator:** installs and runs OSS tools (Sherlock, Maigret, Holehe, theHarvester,
   subfinder, …) in isolation, in parallel, and normalizes their output into one findings list.
3. **Launcher:** for the same target, lists every relevant OSINT Framework entry, filtered
   by free / no-signup / passive, with prefilled links where possible, and opens them on request.
4. One install command on all three OSes. Tools install on demand, without polluting the
   user's Python or PATH.
5. Credit everywhere: author, license, repo link for every tool and site, shown in every
   report and in `trawl credits`.
6. Optional local web dashboard (`trawl serve`) on the same engine.

## Non-goals (v1)

- Its own lookup engines or scrapers. If a tool doesn't exist, we link, not build.
- Scraping osintframework.com. We use its published data file (below).
- A hosted website or any server we run.
- Recursive auto-pivoting (findings are *suggested* as next targets, not auto-run).
- Integrating tools that download or redistribute breached credential dumps. Breach
  *check* services stay as launcher links. *(Claude's call: legal exposure for the
  project and its users; easy to revisit.)*

## Anti-goals (failure even if it "works")

- One broken or rate-limited tool crashes or stalls the whole run.
- Installing trawl breaks the user's existing Python packages or tools.
- Any tool or site shown without credit and license.
- A default run that silently touches the target (active recon) without the user opting in.
- Tool code copied/vendored into this repo (license mess, GPL contamination).

## Constraints / verified facts

- **OSINT Framework data:** `github.com/lockfale/OSINT-Framework`, MIT license, file
  `public/arf.json` (~1.1 MB, actively maintained, last push 2026-10-31). A tree of 33
  top-level categories (Username, Email Address, Domain Name, IP & MAC Address, Telephone
  Numbers, Images/Videos/Docs, Social Networks, …) with **1,171 leaf entries**. 1,072 of them
  carry metadata: `name, url, description, status (live/degraded/down/defunct),
  pricing (free/freemium/paid), opsec (passive/active), registration, api, localInstall,
  googleDork, deprecated, input, output, bestFor`.
- **URLs in arf.json are homepages, not query templates** (only 1 of 1,171 has a placeholder).
  So "target filled in" needs our own overlay (below); without it, the launcher shows the link
  plus what to paste.
- 180 entries point at GitHub (candidate runnable tools); 254 are flagged `localInstall`.
- Must run on Windows natively (no WSL requirement). Tools without Windows support are
  marked unavailable on Windows, not silently broken.
- Python 3.10+ (provided automatically by the one-line installer for users without it).

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (picked)** | **Python CLI + optional localhost dashboard** | Matches the ecosystem (most OSINT tools are Python); per-tool isolated envs; Go tools via prebuilt release binaries. Needs Python on the machine. |
| B | Single Go binary | Easier install, but still has to bootstrap Python for most tools: more complexity, no gain. |
| C | Hosted website | Can't run the tools in a browser; a server doing lookups for strangers means cost, IP bans, and owning every search. Rejected. |

User picked A on 2026-12-09.

## Design

### CLI surface

```
trawl <target> [--type T] [--only a,b] [--skip a,b] [--active] [--open N]
               [--free] [--no-signup] [--out DIR] [--format html,json,md]
trawl links <target> [filters]        # launcher only, no tools run
trawl tools list | install [name|all] | update | doctor | remove
trawl credits [tool|site]
trawl config set <key> <value>        # optional API keys
trawl serve [--port]                  # localhost dashboard, binds 127.0.0.1 only
```

Target auto-detection: email, domain, URL, IPv4/IPv6, phone (E.164 or with
`--region`), crypto address (BTC/ETH/etc. regex), file path (image/doc → metadata tools),
input containing spaces → `name` (person), otherwise username.
`--type` overrides it. Ambiguous input (e.g. `john.smith`) gets a stated guess plus a hint.

*(Claude's call, from builder check)* Two tiers of target type, so every framework category
has a home:
- **Tool-backed:** username, email, domain, url, ip, phone, file. `url` = the domain's
  tool run + URL-specific launcher entries (archives, URL scanners).
- **Launcher-only (v1):** name (person), company, crypto, location, vehicle, and any other
  framework category reachable via `--type`. No tools run, only links. Tools can be added
  later through the same manifest mechanism.
The category map must assign every one of the 33 framework categories to at least one type
(or to `general`, shown by `trawl links --type general`).

### Two registries

1. **Framework catalogue** (launcher): `arf.json` fetched from GitHub on first run, cached in
   the user data dir, refreshed by `trawl tools update` (with a bundled snapshot as an offline
   fallback). A hand-written **category map** links framework categories to target types
   (e.g. `Email Address/*` → email).
2. **Overlay** (shipped in-repo, YAML), keyed by framework entry name/URL:
   - `query_template` for sites that accept the target in the URL
     (e.g. `https://github.com/{username}`, `https://crt.sh/?q={domain}`).
   - Overlay-only entries for useful sites missing from the framework (credited the same way).
3. **Tool manifests** (shipped in-repo, one YAML per tool): name, author, license, repo,
   target types, opsec (passive/active), install method (`python` package/git ref, or
   GitHub release asset pattern per OS/arch), command template, output format, parser id,
   timeout, required API key (optional), platforms supported.

### Tool management

- Tools live under the user data dir (`platformdirs`), e.g. `…/trawl/tools/<name>/`.
- Python tools: one isolated venv each, created with **uv** (installed as a dependency of
  trawl so users don't need it separately). Go/other tools: download the official release
  binary for the current OS/arch and verify its checksum if the release publishes one.
- First run on a target type asks once: "These N tools are needed, install now? [Y/n]".
  `trawl tools install all` does it upfront. `doctor` reports broken/missing tools and fixes.
- Tools are invoked only as subprocesses. Never imported, never vendored.
- **Versions are pinned** *(Claude's call, from builder check)*: each manifest names a vetted
  version (and checksum for binaries) that its parser fixtures were recorded against.
  `trawl tools update` refreshes the framework catalogue and moves tools to the pins in the
  installed trawl release; `--latest` lets advanced users float a tool, with a warning that
  parsing may break. A scheduled CI job checks for new upstream releases and flags drift.
  `doctor` treats "installed ≠ pinned" as a warning, not an error.

### Run engine

- Selected tools run concurrently (asyncio subprocesses) with per-tool timeout and a global
  concurrency cap. Each tool's raw stdout/stderr/output files are kept.
- A parser per tool turns its output into **Findings**:
  `{source_tool, kind (account|email|subdomain|ip|phone_info|metadata|…), value, url,
  confidence, raw_ref}`. Duplicates across tools are merged and keep all sources.
- A tool that fails, times out, hits rate limits, or isn't supported on this OS becomes a
  status line in the report ("holehe: rate-limited, partial results"). The run continues.
- **Opsec:** default runs only passive tool *modes*. `--active` adds modes that touch the
  target directly (port scans, direct DNS brute force, etc.). *(Claude's call: protects users
  from tipping off a target by accident.)* Opsec is declared **per mode in the manifest**,
  not per tool: e.g. theHarvester's passive sources run by default, and its DNS brute-force
  flags are added only under `--active`. "Active" also covers anything likely to notify a
  person (e.g. triggering a password-reset email). Holehe is designed to avoid that, so it
  is passive; the builder verifies this against its current behaviour before shipping.
  Our manifest label wins over the framework's `opsec` tag for runnable tools; the
  framework tag is still shown for launcher links.
- Findings of a different kind (an email found during a domain run) become **leads**
  (see "Subjects, match scoring and leads"). Tools never run on a lead until the user adds it.

### Output

- Live terminal view (rich): per-tool progress, then a summary table of findings and
  a launcher section grouped by category, with free / signup / passive/active tags.
  Dead/deprecated entries are hidden by default (`--all` shows them).
- `--open N` opens the top N prefilled launcher links in the default browser.
- Case folder per run (default `./trawl-cases/<timestamp>-<target-slug>/`): `report.html`
  (self-contained, offline), `report.json`, `report.md`, `raw/` per tool.
- **Credits section in every report**, listing each tool used (author, license, repo) and
  each linked site, with attribution to the OSINT Framework (lockfale, MIT) for the catalogue.

### Local dashboard → replaced by the TUI

*(Superseded 2026-12-09.)* The separate `trawl serve` web app is dropped. The TUI below can
run in a browser instead (`trawl tui --web`), so there is one interface to maintain.

### Proxy / Tor (v1, user decision 2026-12-09)

- `--proxy <url>` (http/https/socks5; Tor = `socks5://127.0.0.1:9050`) and a matching
  `trawl config set proxy` default.
- Each tool manifest declares how it accepts a proxy (flag, env var like `HTTPS_PROXY`/
  `ALL_PROXY`, or `none`). trawl's own network calls (catalogue fetch, tool downloads unless
  `--proxy-downloads` is off) honour it too.
- **Fail closed:** while a proxy is set, tools with no proxy support are refused and listed
  as "skipped: can't be proxied", never run directly. The report records that a proxy was used.

### API keys

Optional. Stored with `keyring` (OS credential store). Tools needing a missing key are
skipped with a one-line hint. No paid API is ever called without a key the user set.

## v1 tool set (builder: verify each license + current CLI before writing its manifest)

| Target | Tools |
|---|---|
| username | Sherlock, Maigret |
| email | Holehe; (GHunt deferred: needs Google session cookies) |
| domain | theHarvester, subfinder (Go binary), dnstwist, crt.sh via launcher/overlay, python-whois/dnspython-style lookup via a small *tool*, not our engine → **builder decides** if a trivial whois/DNS adapter counts as "a tool" or stays a launcher link |
| phone | PhoneInfoga (Go binary) |
| IP | launcher-first; ipwhois-style adapter optional |
| file | ExifTool (official binaries per OS) |

Adding a tool = add one manifest + one parser + fixture test. That's the extension point.

## Phasing

1. Core: target detection, framework catalogue + category map + overlay, `trawl links`,
   credits, reports. (Launcher fully useful on its own.)
2. Orchestrator: tool manager (uv venvs + release binaries), run engine, parsers for the
   v1 tool set, `tools` subcommands, `doctor`.
3. `trawl serve` dashboard; packaging: `pipx install trawl` / `uv tool install trawl` for
   Python users, plus **one-line installers for people without Python** (user decision
   2026-12-09): `install.ps1` (Windows, `irm … | iex`) and `install.sh` (macOS/Linux,
   `curl … | sh`). Each installs uv, then `uv tool install trawl` with a uv-managed Python,
   so nothing pre-installed is needed. No frozen .exe in v1. README with full credits table.

## Testing

- Parsers tested against recorded real outputs (fixtures). No live network in unit tests.
- Detection, catalogue mapping, overlay templating, report rendering unit-tested.
- CI matrix: Windows, macOS, Linux. One live smoke run per OS (install one Python tool + one
  binary tool, run against a known public username/domain).

## Left to the builder

Package layout, CLI framework (Typer/Click), HTML report templating, dashboard stack,
parser internals, exact concurrency defaults, category-map details, which overlay
templates to seed first (aim: top ~50 most useful sites per main target type).


## Addendum 2026-12-09: TUI, subjects, "is it the right person?"

User asks (2026-12-09): a TUI where you enter everything you know about a person or thing,
and tools run on whatever they can use; plus a way to make sure results are about the right
person. User decision: **new leads wait for the user's OK, never auto-followed.**

### Why this shape

Multiple known facts are also how you tell the right person from a namesake: a profile that
matches the name, city and email you entered is far more likely to be them than one that
only shares a username. A wrong match can hurt a real person, so trawl presents evidence
and the user decides; it never declares an identity confirmed on its own.

### Approaches for the TUI

| | Approach | Trade-off |
|---|---|---|
| **A (picked, Claude's call)** | **Textual** | Python (same stack), works in Windows Terminal/macOS/Linux terminals, mouse + keyboard, tested with its Pilot API, and the same app runs in a browser via textual-serve, which replaces the web dashboard. |
| B | prompt_toolkit / urwid | Lower-level; we'd hand-build layout, tables, focus; no browser mode. |
| C | Keep a web dashboard instead | Two UIs or no terminal UI; the user asked for a TUI. |

### Subjects (the new unit of work)

- A **subject** is one person/organization/thing under investigation: a label plus a list of
  **facts**. `Fact(kind, value, source: "user"|"lead", from_finding: str|None, added_at)`.
  Kinds = all target types (username, email, domain, url, ip, phone, file, name, company,
  crypto, location, vehicle). Several facts of the same kind are fine (two emails, three usernames).
- Each subject has a persistent folder `<cases_dir>/<slug>/`: `subject.json` (facts, findings,
  verdicts, run history), `runs/<timestamp>/raw/<tool>/…`, and `report.html/.json/.md`
  regenerated on every change. Reopening a subject restores everything.
- `trawl <target>` (one-shot CLI) still works: it creates a subject with that one fact,
  runs, writes the report. Plain `trawl` with no arguments, or `trawl tui`, opens the TUI.

### Running

- Adding a fact runs every installed tool that accepts that fact's kind (passive modes
  unless the subject's **Active** toggle is on). Missing tools: one prompt to install.
- Launcher-only kinds (name, company, location…) add no tool runs; they feed **match
  scoring** and the **Links** tab.
- Facts can be re-run, and removed (their findings stay but lose that fact as evidence).

### Findings carry profile attributes

`Finding` gains `attributes: dict[str, list[str]]` with normalized keys where a tool exposes
them: `name`, `location`, `bio`, `emails`, `usernames`, `urls`, `phones`, `created`, `image`.
Maigret's profile extraction is the main source; other tools fill what they can (theHarvester
emails/hosts, ExifTool GPS/author). Plus `seed_fact` (which fact produced it).

### Match scoring (deterministic and explainable, no ML)

For each finding, compare its attributes to the subject's facts **other than the fact that
produced it**:
- email/phone/domain/url: exact (normalized) match → strong evidence.
- username: a different known username appearing in the profile's links/usernames → strong.
- name: normalized token match (case/accents folded, order-insensitive; all tokens of the
  known name present) → medium; single token → none.
- location: known location string contained in the profile location (folded) → medium.
- corroboration: the same account URL found from two different facts → strong.
Level: **strong ●●●** = ≥2 independent matches or ≥1 strong + 1 medium; **possible ●●○** =
1 match; **unverified ●○○** = only the seed (e.g. username exists). Every finding shows its
reasons ("name + city match", "only shares the username"). Colour is never the only signal.
Scoring never marks anything confirmed.

### Verdicts

Each finding is **unreviewed**, **confirmed (it's them)** or **rejected (not them)**, set only
by the user (`y` / `n` / `u`). Reports list confirmed first, then unreviewed by score;
rejected are hidden from reports (kept in `subject.json`, viewable via a toggle). Rejected
findings never produce leads and never count as evidence.

### Leads (user decision: wait for OK)

Emails, usernames, domains, phones, URLs found in non-rejected findings' attributes that are
not already facts become **leads**, each showing where it came from and that finding's score.
`enter` adds a lead as a fact (`source: "lead"`, `from_finding` set), which then runs its tools.
Leads are never run automatically.

### TUI layout

```
┌ trawl · Subject: Jordan Lee ─────────────── [Active: off] [Proxy: none] ┐
│ Facts                  │ Tools                                         │
│  name   Jordan Lee     │  ✓ maigret   jlee_dev     41 accounts         │
│  email  j@lee.dev      │  ⟳ holehe    j@lee.dev                        │
│  user   jlee_dev       │  – sherlock  not installed  [i] install       │
│  loc    Toronto        │                                               │
│  [a] add fact          │                                               │
├─ Findings ─ Leads ─ Links ─ Credits ──────────────────────────────────┤
│ ●●● github.com/jlee_dev   name + city + email match       unreviewed  │
│ ●○○ reddit.com/u/jlee_dev only shares the username        unreviewed  │
│ (detail pane: attributes, reasons, source tool + credit, raw output)  │
└ y it's them · n not them · a add fact · r re-run · o open · ? help ───┘
```
- Start screen: list of saved subjects + "New subject".
- Tabs: **Findings** (filter: all / strong / confirmed / rejected), **Leads**, **Links**
  (launcher links for every fact, grouped by fact then category, `o` opens), **Credits**.
- Keyboard-first, mouse works. Follows the design-restraint rules (≤4 text styles, one accent).
- `trawl tui --web` serves it on 127.0.0.1 via textual-serve.

### Effect on the plan

Tasks 1–5, 7, 8, 9 unchanged. Task 6 gains Subject/Fact/verdict models + subject persistence;
Task 10 parsers fill `attributes`; Task 11's engine works per subject (one-shot CLI wraps it);
new scoring + leads task; Task 12 becomes the Textual TUI (UI built by Claude); Task 13 unchanged.
