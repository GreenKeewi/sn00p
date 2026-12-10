# OSINT tool manifest research

Researched 2026-12-09. Sources: GitHub API (`gh api`), PyPI JSON, and source files read at the **release tag** unless noted. Nothing was installed or run. I downloaded three release archives only to list their contents (`unzip -l` / `tar -t`) and check SHA-256 values.

Opsec labels used below:
- **Passive** means only third-party services see the identifier.
- **Active** means the target's own infrastructure (web, mail or authoritative DNS) is contacted, or the account owner could notice.
- "DNS-only" (theHarvester calls this P1) means lookups go through resolvers, so the target's authoritative nameservers can log them. That is not a direct connection to the target.

---

## 1. Sherlock

### 1. Identity
- Credited: "Creator - Siddharth Dushantha", "MIT © Sherlock Project" (https://github.com/sherlock-project/sherlock/blob/master/docs/README.md). PyPI lists author Siddharth Dushantha and maintainer Paul Pfeister (https://pypi.org/pypi/sherlock-project/json).
- License: **MIT** (https://github.com/sherlock-project/sherlock, from `gh api repos/sherlock-project/sherlock/license`).
- Repo: https://github.com/sherlock-project/sherlock

### 2. Version and maintenance
- Latest release **v0.16.2**, GitHub release 2026-09-08 (https://github.com/sherlock-project/sherlock/releases/tag/v0.16.2). PyPI upload was 2026-09-10.
- Maintained: yes. The latest commit is 2026-12-03 (Python 3.9 annotation fixes), and pushes continue to 2026-12-09.

### 3. Install
- PyPI package **`sherlock-project`**, entrypoint **`sherlock`** (`sherlock_project.sherlock:main`), **Python >=3.9,<4.0** (https://pypi.org/pypi/sherlock-project/json; https://github.com/sherlock-project/sherlock/blob/master/pyproject.toml).
- There are no release binaries; the release has zero assets. The documented installs are pipx/pip/uv, Docker `sherlock/sherlock`, and dnf (docs/README.md).
- Dependencies include `requests`, `requests-futures`, `PySocks`, `pandas<3`, `openpyxl`, `stem`, `colorama`.

### 4. Windows
- Pure Python, so it runs natively.
- Known breakage: on **free-threaded CPython 3.14t on Windows**, `pandas<3` has no wheel, so pip tries a source build and fails with `meson ... vswhere.exe`. Open fix: PR #3254 (https://github.com/sherlock-project/sherlock/pull/3254), issue #3241. Use regular CPython 3.10–3.13 or 3.14 (non-t).
- Open PR #3178 fixes Windows CLI test invocation. That is tests only.

### 5. Machine-readable output
- **No JSON output.** `-j/--json` is the *input* site-data file, not output (https://github.com/sherlock-project/sherlock/blob/v0.16.2/sherlock_project/sherlock.py, argparse `--json JSON_FILE "Load data from a JSON file..."`). JSON export exists only in open PRs #3216 and #3302.
- Best available is CSV: `sherlock USERNAME --csv --no-color --local --timeout 15`
  - The CSV is written to **`<username>.csv` in the CWD**, or into `-fo DIR`. `-o/--output` does **not** apply to CSV; it only names the `--txt` file. Source: sherlock.py `if args.csv: result_file = f"{username}.csv"`.
  - CSV columns: `username,name,url_main,url_user,exists,http_status,response_time_s`. `exists` is one of `Claimed|Available|Unknown|Illegal|WAF` (result.py `QueryStatus`). Only Claimed rows are written unless `--print-all` is given.
  - Stdout lines (`--no-color`) look like `[+] SiteName: https://...`, with `[-] Site: Not Found!` when `--print-all` is set.
- Colour: `--no-color`. There is no banner flag and no interactive prompts. Do **not** pass `-b/--browse`, which opens a browser.
- `--txt` writes `<username>.txt`. In v0.16.2 this happens only when `--txt` is given; the docs README is stale and implies it is the default.

### 6. Proxy
- `--proxy/-p PROXY_URL`, for example `socks5://127.0.0.1:1080`. It is passed as requests `proxies={"http":p,"https":p}` (sherlock.py around line 317). Accepted schemes: `http://`, `https://`, `socks5://`, `socks5h://`; SOCKS works through the bundled PySocks.
- Env vars: it uses `requests.session()`, whose default `trust_env=True`, so `HTTP(S)_PROXY`, `ALL_PROXY` and `NO_PROXY` are honoured.
- **Leak:** `--proxy` is not applied to the startup requests. The GitHub release check (`https://api.github.com/repos/sherlock-project/sherlock/releases/latest`), the manifest fetch (`https://data.sherlockproject.xyz`) and the exclusions list (`raw.githubusercontent.com/.../false_positive_exclusions.txt`) use plain `requests.get` (sherlock.py line ~705; sites.py lines 11–12, 127, 164). Set the env proxy as well if every request must be proxied.

### 7. Opsec
- **Passive.** It only sends HTTP requests to third-party platforms' profile URLs. It does not contact infrastructure owned by the target.
- NSFW sites are excluded unless `--nsfw` is given.

### 8. API keys
- None.

### 9. Subprocess gotchas
- Every run makes a network update check to the GitHub API and prints `Update available!...` to **stdout**. There is no flag to disable it.
- Without `--local`, the site manifest is downloaded from data.sherlockproject.xyz on every run. `--local` uses the bundled data.json and also skips the upstream exclusions.
- The default `--timeout` is **60 s** per request, with 20 worker threads over 400+ sites. Pass `--timeout 10–20`.
- Exit codes: 0 on completion, including SIGINT (the handler calls `sys.exit(0)`). It exits 1 for argument conflicts, an unknown `--site`, or a data-load error.
- Output files land in the CWD, so run it in a temp dir or use `-fo DIR`.

---

## 2. Maigret

### 1. Identity
- Credited: "MIT © Maigret"; PyPI author **Soxoj** (https://pypi.org/pypi/maigret/json).
- License: **MIT**.
- Repo: https://github.com/soxoj/maigret

### 2. Version and maintenance
- Latest release **v0.6.7**, 2026-11-21 (https://github.com/soxoj/maigret/releases/tag/v0.6.7).
- Very active: there were three commits on 2026-12-09.

### 3. Install
- PyPI **`maigret`**, entrypoint **`maigret`**, **Python >=3.10,<4.0** (PyPI JSON). The optional `maigret[pdf]` extra needs system graphics libraries.
- Release assets: **only `maigret_standalone.exe`** (Windows, PyInstaller). There are **no checksum files**, no macOS or Linux binaries, and no zip; the exe is a bare single file. Linux also has a snap (amd64/arm64) and Docker `soxoj/maigret` (README https://github.com/soxoj/maigret/blob/main/README.md).
- The v0.6.7 release notes say the "Windows exe is built from the released code, natively on Windows, with PDF support".

### 4. Windows
- Native, via pip or the standalone exe.
- The exe detects a double-click launch and then prompts for a username and waits for Enter. That only happens when there are **no argv args and the console process count is 1** (https://github.com/soxoj/maigret/blob/main/pyinstaller/maigret_standalone.py). It also forces UTF-8 stdout to avoid `UnicodeEncodeError` when output is redirected.
- v0.6.7 fixed `--xmind` crashing on Windows (PR #3143).

### 5. Machine-readable output
- `maigret USERNAME -J ndjson -fo OUTDIR --no-color --no-progressbar --no-recursion --timeout 15`
  - It writes **`OUTDIR/report_<USERNAME>_ndjson.json`** (or `_simple.json`), but **only to a file, at the end of the scan**. Nothing goes to stdout (maigret.py `report_filepath_tpl`, `save_json_report`).
  - `-J/--json {simple,ndjson}` (report.py `SUPPORTED_JSON_REPORT_FORMATS`). `simple` is one object keyed by site name. `ndjson` is one line per found site and adds `"sitename"`.
  - Only **CLAIMED** sites are included. Key fields are `status: {username, site_name, url, status, ids, tags, keywords, keyword_match_status}` (result.py `json()`), plus the site-result fields (`url_user`, `url_main`, `http_status`, `rank`, `site{...}`) (report.py `generate_json_report`).
  - `--csv`, `--txt`, `--html`, `--pdf`, `--md`, `--xmind`, `--graph` and `--neo4j` also exist.
- Suppress noise with `--no-color` and `--no-progressbar`. Stdout prints `[+] Site: URL` lines as results arrive. The `main` branch adds an "agents" epilog recommending exactly the flags above (`AGENTS_HELP`); v0.6.7 does not have that epilog, but its flags are the same.

### 6. Proxy
- `--proxy/-p URL`: `http://`, `https://`, `socks4://`, `socks5://`, `socks5h://`. It uses aiohttp_socks `ProxyConnector`, and the curl_cffi checker for TLS-fingerprint sites. SOCKS5 schemes are normalised so DNS resolves at the proxy (https://github.com/soxoj/maigret/blob/main/maigret/checking.py lines ~64–117, 339–360).
- `--tor-proxy` (default `socks5://127.0.0.1:9050`) and `--i2p-proxy` (default `http://127.0.0.1:4444`) only apply to .onion and .i2p sites.
- Env: aiohttp `ClientSession(trust_env=True)` (present in v0.6.7 checking.py), so `HTTP_PROXY`/`HTTPS_PROXY` are honoured. aiohttp does not honour SOCKS from env.
- The DB auto-update also receives `proxy=args.proxy`.

### 7. Opsec
- **Passive** against third-party sites.
- Caveats:
  - Recursive search is **on by default**. It extracts other usernames and IDs from found profiles and searches them too, which expands scope to identifiers that may belong to other people. Use `--no-recursion` and `--no-extracting`.
  - `--with-domains` does DNS lookups of username-derived domains through aiodns, which bypasses the proxy.
  - `--cloudflare-bypass` sends checks through a local FlareSolverr.
  - `--ai` sends results to OpenAI.

### 8. API keys
- None needed for core checks.
- `--ai` needs `OPENAI_API_KEY` env or `openai_api_key` in settings.json (maigret.py).
- Settings are read from package `resources/settings.json`, `/etc/maigret/settings.json`, `~/.maigret/settings.json` and `./settings.json` (CWD) (https://github.com/soxoj/maigret/blob/main/maigret/settings.py).

### 9. Subprocess gotchas
- It **always creates `./reports` in the CWD**, even with no report flags (`os.makedirs(path.join(os.getcwd(), args.folderoutput))`). Set `cwd` to a temp dir or pass `-fo`.
- It auto-updates the site DB from GitHub at most every 24 h and caches it in `~/.maigret/` (db_updater.py `MAIGRET_HOME`). Use `--no-autoupdate` for reproducible runs.
- **`./settings.json` in the CWD is loaded automatically.** An unrelated file there will be picked up.
- Defaults are top 500 sites, timeout 30 s and 100 connections (resources/settings.json). `-a` scans all 10k+ sites and takes minutes.
- Exit codes: 0 ok (also "no usernames"); 1 crash or KeyboardInterrupt; 2 DB missing, no sites, or reports dir not writable; 3 settings load failure (maigret.py).
- Settings in CWD or `~/.maigret` can silently enable report flags.

---

## 3. Holehe

### 1. Identity
- Credited: **megadose** (GitHub display name "Palenath"; "Twitter: @palenath" is printed by the tool).
- License: **GPL-3.0** (https://github.com/megadose/holehe/blob/master/LICENSE.md; README).
- Repo: https://github.com/megadose/holehe

### 2. Version and maintenance
- There are **no GitHub releases** (`/releases/latest` returns 404).
- PyPI **1.61**, uploaded **2022-07-21** (https://pypi.org/pypi/holehe/json).
- Last commit **2024-09-10**. **Unmaintained: no commits in 2025 or 2026.** There are 120+ open issues and many open fix PRs. One commenter in issue #292 calls it "dead".

### 3. Install
- PyPI **`holehe`**, entrypoint **`holehe`** (`holehe.core:main`) (https://github.com/megadose/holehe/blob/master/setup.py).
- There is **no `python_requires`** and dependencies are unpinned: `termcolor, bs4, httpx, trio, tqdm, colorama`. PyPI ships an sdist only (`holehe-1.61.tar.gz`).
- There are no binaries.
- **PyPI 1.61 ≠ GitHub master.** Master added `facebook.py` (2024), which does `import requests`, but `requests` is not a dependency. A master install crashes on module import (issue #278, https://github.com/megadose/holehe/issues/278). Prefer the PyPI 1.61 pin.

### 4. Windows
- Pure Python and nominally works.
- Open Windows install/run issues: #218 (https://github.com/megadose/holehe/issues/218) and #292 (https://github.com/megadose/holehe/issues/292). Both are unresolved.

### 5. Machine-readable output
- **No JSON.** The only structured option is `-C/--csv`, which writes **`holehe_<unix_ts>_<email>_results.csv` into the CWD** (core.py `export_csv`).
- Invocation: `holehe EMAIL --only-used --no-color --no-clear -C -T 10`
- Per-module result schema (README "Module Output"; module files): `name, domain, method, frequent_rate_limit, rateLimit, exists, emailrecovery, phoneNumber, others`. Errored modules instead get `{name, domain, rateLimit, error:true, exists:false, emailrecovery, phoneNumber, others}`.
- Flags: `--no-color`, and `--no-clear`, which prevents an ANSI clear-screen (`\033[H\033[J`) before results. Credit/banner lines always print. A tqdm progress bar is shown.
- Stdout lines: `[+] domain ...` (used), `[-]` (not used), `[x]` (rate limit), `[!]` (error).

### 6. Proxy
- **No proxy flag.** Issue #166 and PR #317 are open (https://github.com/megadose/holehe/issues/166).
- It uses `httpx.AsyncClient(timeout=...)`, whose default is `trust_env=True`, so **`HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`/`NO_PROXY` are honoured**. SOCKS needs `httpx[socks]` (socksio) installed.

### 7. Opsec and notification risk
- Method: it probes each service's **register / login / password-recovery** endpoints with the email (README module table: "Method" column).
- Notification: the README claims "Does not alert the target email" and links issue #12 (https://github.com/megadose/holehe/issues/12). There, the author answers: "on sites that use the password function, the user is not at all alert! I have tested on all the sites... if you find one... I would remove it". This is the author's own testing claim, not a guarantee, and it dates from 2020.
- The modules that use **password-recovery flows** are `adobe`, `mail_ru`, `odnoklassniki` and `samsung`. `-NP/--no-password-recovery` excludes exactly these four (core.py `get_functions`).
  - Samsung (issue #92, https://github.com/megadose/holehe/issues/92): the contributor says no alert was received because the script stops after reading the masked phone and does not confirm the reset.
  - The `odnoklassniki` module requests OK's recover URL. `mail_ru` returns masked recovery phones and emails.
- No issue in the tracker reports a confirmed notification email. (I searched "notification", "alert", "email sent", "received an email" and found only #12 and #92.) The project is unmaintained, though, and site flows change.
- **Recommendation:** treat holehe as **semi-active**. It touches the target's accounts on third-party services and could trigger security logs or alerts, especially the "login" modules (amazon, ebay, yahoo, etc.). Always pass `-NP`.
- The default module set also includes adult sites (pornhub, xvideos, xnxx, redtube).

### 8. API keys
- None.

### 9. Subprocess gotchas
- **It self-updates via pip.** `check_update()` runs on every start, *before argparse*. If PyPI's version ≠ 1.61, it runs `pip install --upgrade holehe` and exits ("Holehe has just been updated"). The same check crashes offline, firewalled or proxy-blocked runs with `httpx.ConnectError`, even for `--help` (issue #333, https://github.com/megadose/holehe/issues/333).
- **`-C` exits with code 1 on success**: `exit("All results have been exported to ...")` writes the message to stderr.
- **The CSV export crashes** with `ValueError: dict contains fields not in fieldnames` whenever any module errors, because the error dicts carry an extra `error` key (issue #330).
- Only the **first** email argument is used.
- Rate limits are common; the README advice is "Change your IP".
- The default timeout is 10 s. All ~120 modules run concurrently through trio.

---

## 4. theHarvester

### 1. Identity
- Credited (pyproject authors): **Christian Martorella, Jay Townsend, Matt Brown** (https://github.com/laramies/theHarvester/blob/4.11.1/pyproject.toml).
- License: **GPL-2.0-only**. `license = "GPL-2.0-only"` is in pyproject at 4.11.1, and GitHub detects GPL-2.0.
- Repo: https://github.com/laramies/theHarvester

### 2. Version and maintenance
- Latest release **4.11.1**, 2026-06-03 (https://github.com/laramies/theHarvester/releases/tag/4.11.1). It has no assets.
- Very active: commits up to 2026-12-07.
- **`master` is 621 commits ahead of 4.11.1** and is a large rewrite: P0/P1/P2 activity classes, JSONL output, a SQLite evidence store, HarvestView, and Python 3.14. Everything below describes **4.11.1** unless marked "master".

### 3. Install
- **Not on PyPI in usable form.** PyPI `theHarvester` is a stale **0.0.1 from 2019-02-04** (https://pypi.org/pypi/theHarvester/json). Do not `pip install theHarvester`.
- Install from the git tag with `uv sync` then `uv run theHarvester` (README), or `pip install git+https://github.com/laramies/theHarvester@4.11.1`.
- Entrypoint **`theHarvester`** (`theHarvester.theHarvester:main`).
- Python: **>=3.12** at 4.11.1; **master requires >=3.14** (master pyproject `requires-python = ">=3.14"`; README "requires Python 3.14 and uv").
- Dependencies are pinned and heavy: aiohttp, playwright, fastapi, uvicorn, censys, shodan, uvloop/winloop, and more.
- Distro packages exist (Kali etc., via the repology badge in the 4.11.1 README).

### 4. Windows
- Supported in code: `theHarvester.py` installs `winloop` on win32 and pyproject has `winloop; platform_system == 'Windows'`.
- Known breakage **in 4.11.1**: winloop rejects Playwright's `startupinfo` argument, so **`--screenshot` fails on Windows**. The fix was merged into master 2026-08-20 and is unreleased (PR #2575, https://github.com/laramies/theHarvester/pull/2575).
- More Windows portability fixes landed on master in 2026-11/12 (PR #2687) and are unreleased.

### 5. Machine-readable output (4.11.1)
- `theHarvester -d example.com -b crtsh,certspotter,otx -q -f OUT`
- `-f NAME` writes **`NAME.json` and `NAME.xml`**, files only. A relative name is sanitised and written to the CWD (`__main__.py` lines ~236–250, ~1715–1775).
- JSON keys (sort_keys): `cmd, emails, hosts, ips, asns, interesting_urls, linkedin_people, linkedin_links, people, shodan, takeover_results, trello_urls, twitter_people, vhosts`. A key is present only when non-empty. `hosts` entries are `host:ip` strings when resolution ran.
- Noise: `-q/--quiet` only suppresses missing-API-key warnings. **The banner always prints** (`Core.banner()` in `entry_point`), and there is no colour flag.
- Master: `-f report` writes `report.jsonl` plus `.json` and `.xml`, and runs are also stored in SQLite (README master).

### 6. Proxy (4.11.1)
- `-p/--proxies` is a boolean. It picks proxies from **`proxies.yaml`** (`http:` and `socks5:` lists of `ip:port`), read from `~/.theHarvester/`, `/etc/theHarvester/` or `/usr/local/etc/theHarvester/` (lib/core.py `CONFIG_DIRS`, `proxy_list`).
- **Env vars are not honoured.** It uses aiohttp `ClientSession(...)` without `trust_env` (lib/core.py ~455, 687, 703).
- Proxies cover HTTP source queries only. DNS, Playwright and the Shodan library are not proxied. Master documents this as "proxy mode scoped to HTTP transport" and made `-p` fail closed (PR #2588, ADR 0008/0009).

### 7. Opsec (4.11.1 flags; classes from the master README "Activity and scope")
- **Passive (P0):** the third-party `-b` sources, e.g. crtsh, certspotter, otx, rapiddns, hackertarget, urlscan, waybackarchive, duckduckgo.
- **DNS-only (P1):**
  - `-r/--dns-resolve` (resolve found hosts)
  - `-n/--dns-lookup` (reverse DNS)
  - **`-c/--dns-brute`** (wordlist brute force; high query volume against the target's names)
  - source `shodanInternetDB`, which resolves the target domain itself via `socket.getaddrinfo` (discovery/shodan_internetdb.py)
  - `pentesttools` and `shodan` are also classed P1 in master
- **Active (P2):**
  - `-t/--take-over` (HTTP to discovered hosts)
  - `--screenshot DIR` (Chromium visits hosts)
  - `-a/--api-scan` (probes API paths on the target)
  - source `criminalip`, which asks CriminalIP to scan the target and needs a key
- **`-b all` in 4.11.1 is NOT purely passive.** `Core.get_supportedengines()` includes `shodanInternetDB` (always runs, no key), plus `criminalip` and `pentesttools` when keyed (lib/core.py at 4.11.1). Master changed `-b all` to P0 sources only. **Never pass `-b all` on 4.11.1 for passive runs; list the sources explicitly.**
- `-s/--shodan` sends discovered hosts to the Shodan API.

### 8. API keys
- Keys go in **`api-keys.yaml`**, looked up in `~/.theHarvester/`, then `/etc/theHarvester/`, then `/usr/local/etc/theHarvester/`. **If none is found, a default is created at `~/.theHarvester/api-keys.yaml`** (lib/core.py `_read_config`).
- There is no env-var override in 4.11.1.
- Keyed sources include bevigil, brave, bufferoverun, builtwith, censys (id+secret), criminalip, dehashed, dnsdumpster, fofa (key+email), fullhunt, github-code, hunter, hunterhow, intelx, leakix, leaklookup, netlas, onyphe, pentestTools, projectDiscovery, rocketreach, securityscorecard, securityTrails, shodan, tomba (key+secret), venacus, virustotal, whoisxml, windvane and zoomeye (`Core._API_KEY_FIELDS`).
- The REST API key is `THEHARVESTER_API_KEY`.

### 9. Subprocess gotchas
- It writes state outside the CWD: `~/.local/share/theHarvester/stash.sqlite` (this path is used on Windows too, via expanduser) and `~/.theHarvester/*.yaml` (auto-created).
- The `-l` limit defaults to 500. Some HTTP sources use 12-minute timeouts ("By default, timeout is 5 minutes, changed to 12-minutes", lib/core.py), so set an outer wall-clock timeout.
- `--screenshot` needs Playwright browsers installed (`playwright install`).
- Exit codes: 0 on normal completion, 1 on invalid source or unhandled exception. Errors are printed to stdout, not stderr.
- If you track master, the CLI, flags, output format and Python version all differ, so pin the tag.

---

## 5. subfinder

### 1. Identity
- Credited: "made with 🖤 by the **projectdiscovery** team" (README).
- License: **MIT**.
- Repo: https://github.com/projectdiscovery/subfinder

### 2. Version and maintenance
- Latest release **v2.17.0**, 2026-10-08 (https://github.com/projectdiscovery/subfinder/releases/tag/v2.17.0).
- Very active: commits on 2026-12-09.

### 3. Install
- Not Python. Use `go install -v github.com/projectdiscovery/subfinder/v2/cmd/subfinder@latest` (README says it needs go1.26.x), or release binaries.
- **Release assets** (goreleaser, CGO_ENABLED=0, **zip** for all OSes; https://github.com/projectdiscovery/subfinder/blob/v2.17.0/.goreleaser.yml):

| OS | x86_64 | arm64 |
|---|---|---|
| Windows | `subfinder_2.17.0_windows_amd64.zip` | `subfinder_2.17.0_windows_arm64.zip` |
| macOS | `subfinder_2.17.0_macOS_amd64.zip` | `subfinder_2.17.0_macOS_arm64.zip` |
| Linux | `subfinder_2.17.0_linux_amd64.zip` | `subfinder_2.17.0_linux_arm64.zip` |

- Builds also exist for linux_386, linux_arm and windows_386.
- Note the casing: the OS token is `macOS` and the arch token is `amd64`.
- **Exe path:** at the archive **root**, `subfinder.exe` on Windows and `subfinder` elsewhere, alongside `LICENSE.md` and `README.md`. I verified this by listing the windows_amd64 and macOS_arm64 zips.
- **Checksums:** `subfinder_2.17.0_checksums.txt` (sha256, `<hash>  <file>` format). There is no signature file.
- Docker: `projectdiscovery/subfinder`.

### 4. Windows
- Native static Go binary for amd64 and arm64. No open Windows issues were found.

### 5. Machine-readable output
- `subfinder -d example.com -oJ -silent -nc -duc [-cs] [-o out.jsonl]`
  - `-oJ/-json` gives **JSONL on stdout**, one object per subdomain: `{"host","input","source"}`. With `-cs` it is `{"host","input","sources":[...]}`; with `-nW -oI` it is `{"host","ip","input","source"}`. `wildcard_certificate` is optional (pkg/runner/outputter.go).
  - `-silent` removes the banner and info lines. `-nc` disables colour. `-duc` disables the update check.
- `-timeout` (default 30 s per request) and `-max-time` (default 10 min overall).

### 6. Proxy
- `-proxy URL`: `Transport.Proxy = http.ProxyURL(url)` (pkg/subscraping/agent.go). Go's transport accepts `http://`, `https://` and `socks5://`; the help text says "http proxy".
- **Env vars are NOT honoured for source requests.** It builds a custom `http.Transport` with no `Proxy: http.ProxyFromEnvironment`, so `HTTP(S)_PROXY` is ignored unless `-proxy` is set.
- DNS resolution under `-nW` goes to the resolvers directly and is not proxied.

### 7. Opsec
- Default is **passive**: third-party sources only (README: "passive subdomain enumeration").
- `-nW/-active` and `-oI` **resolve every found subdomain** through public resolvers (defaults are Cloudflare, Google and Yandex, pkg/resolve/client.go), or through `-r`/`-rL`. That is DNS-only (P1), and the target's authoritative NS sees the queries.
- `-all` uses all sources, which is slower and still passive.

### 8. API keys
- Keys go in **`provider-config.yaml`** at `$CONFIG/subfinder/provider-config.yaml`, where `$CONFIG` is Go's `os.UserConfigDir()`:
  - Windows: `%AppData%\subfinder\`
  - macOS: `~/Library/Application Support/subfinder/`
  - Linux: `~/.config/subfinder/`
  - Sources: https://github.com/projectdiscovery/subfinder/blob/v2.17.0/pkg/runner/options.go and https://github.com/projectdiscovery/utils/blob/main/folder/std_dirs.go
- Overrides: `-pc FILE`, or env `SUBFINDER_PROVIDER_CONFIG` / `SUBFINDER_CONFIG`.
- **Values in the YAML may be `$ENVVAR`** references, which are substituted from the environment (`fileutil.SubstituteConfigFromEnvVars`).
- `subfinder -ls` lists sources: `*` means a key is required, `~` means a key is optional. `-ck` checks keys.

### 9. Subprocess gotchas
- **It auto-creates `provider-config.yaml`** in the config dir on first run.
- The update check contacts ProjectDiscovery unless `-duc` is passed.
- `-all` can be slow, bounded by `-max-time` (default 10 min).
- Exit codes: 1 on fatal errors (`gologger.Fatal`), 0 otherwise, including zero results.
- `-o` writes a file; `-oD` applies to `-dL` only.

---

## 6. dnstwist

### 1. Identity
- Credited: **Marcin Ulikowski** (PyPI author; GitHub `elceef`).
- License: **Apache-2.0**.
- Repo: https://github.com/elceef/dnstwist

### 2. Version and maintenance
- Latest release **20250130**, 2025-01-30 (https://github.com/elceef/dnstwist/releases/tag/20250130). PyPI has the same version.
- **No commits in 2026.** The last commit is 2025-04-15, which made globals adjustable through environment variables and is unreleased. The project is stable but quiet.

### 3. Install
- PyPI **`dnstwist`**, entrypoint **`dnstwist`** (`dnstwist:run`). There is **no `python_requires`**; the classifiers only say "Python :: 3".
- The base install has **zero dependencies**: DNS then falls back to `socket.getaddrinfo`, with a printed warning "DNS features are limited".
- `dnstwist[full]` adds `dnspython, geoip2, ppdeep, py-tlsh, tld, idna` (https://github.com/elceef/dnstwist/blob/20250130/requirements.txt).
- Optional `--phash` and `--screenshots` need `selenium`, `Pillow` and Chrome/chromedriver.
- No binaries. Docker `elceef/dnstwist`; apt and brew packages exist (README).

### 4. Windows
- Pure Python. Colours are disabled on win32 (`if sys.platform != 'win32' and sys.stdout.isatty()`).
- **`dnstwist[full]` on Windows needs a C/C++ compiler**, because **py-tlsh 5.0.0 ships an sdist only** (https://pypi.org/pypi/py-tlsh/json). Workaround: install `dnstwist dnspython tld idna ppdeep geoip2` without py-tlsh.
- An old Windows Unicode install issue (#180) is closed.

### 5. Machine-readable output
- `dnstwist --format json --registered --nameservers 1.1.1.1 example.com`
  - The JSON array (indent 4) goes to stdout. Each object has `fuzzer, domain` and, when present, `dns_a, dns_aaaa, dns_mx, dns_ns, geoip, whois_created, whois_registrar, banner_http, banner_smtp, mx_spy, ssdeep|tlsh, phash`. The original domain has fuzzer `*original`.
  - `--format csv` and `--format list` also exist.
- Progress, banner and colour are only printed for `--format cli` **and** a TTY (`p_cli`), so JSON mode is clean. Errors go to stderr.
- `-o FILE` opens with mode **`'x'`** (exclusive create), so it **fails if the file exists** (dnstwist.py ~1401–1406).

### 6. Proxy
- **No proxy flag.** Issue #205 answer: set `$http_proxy`/`$https_proxy` (https://github.com/elceef/dnstwist/issues/205).
- The env proxy applies only to HTTP features: `--lsh` uses `urllib`, which honours `getproxies()`, and `--phash` passes `--proxy-server` from env to Chrome (dnstwist.py ~463–466).
- **These bypass any proxy:**
  - DNS over UDP through dnspython (DoH through `--nameservers https://.../dns-query` goes via dnspython's HTTPS transport; whether that honours env proxies is unverified)
  - WHOIS (TCP 43)
  - `-b` banners (raw TCP 80/25)
  - `-m` SMTP checks

### 7. Opsec: does default or `--registered` touch the target?
- **Default mode resolves every permutation *and the original domain*.** The original is always added as fuzzer `*original` (dnstwist.py ~825) and gets NS, A, AAAA and MX lookups. These are DNS lookups through resolvers (P1), so the target's authoritative NS may see one lookup each. The many lookalike queries hit *other* owners' DNS.
- **`--registered` is only an output filter.** It is applied after scanning, in `fuzz.permutations(registered=...)` (~1581), so network behaviour is identical to the default.
- **Fully offline:** `--format list` returns before any DNS (~1460).
- **Active flags:**
  - `-b/--banners` sends HTTP `HEAD /` to port 80 and reads the SMTP banner on port 25 for every resolved domain, **including the original**, so it contacts the target's web and mail servers.
  - `--lsh` **fetches the original domain's web page**, then each lookalike's.
  - `--phash` and `--screenshots` **render the original page** in headless Chrome, then each lookalike.
  - `-m/--mxcheck` skips the original but connects to lookalikes' MX servers and sends `EHLO` / `MAIL FROM: randombob1986@<target-domain>` / `RCPT TO:`. No DATA is sent, but the target's domain name appears in third-party mail logs.
  - `-w/--whois` queries WHOIS servers (third-party).
  - `-g/--geoip` is local (GeoLite2 mmdb).

### 8. API keys
- None.
- GeoIP needs a local MaxMind DB: env `GEOLITE2_MMDB`, default `GeoLite2-Country.mmdb` next to dnstwist.py.

### 9. Subprocess gotchas
- Permutation counts grow fast with domain length.
- Default threads are `min(32, cpu+4)`, with DNS timeout 2.5 s × 2 retries. Pass `-t` and fast `--nameservers`.
- If no domains match, **nothing is printed**, not even `[]`. Treat empty stdout as an empty list.
- Exit codes: 0 normally; 2 on argparse errors; 1 when the `--lsh` or `--phash` initial fetch fails.
- On master (unreleased), the env vars `REQUEST_TIMEOUT_DNS`, `REQUEST_RETRIES_DNS`, `REQUEST_TIMEOUT_HTTP`, `REQUEST_TIMEOUT_SMTP` and `WEBDRIVER_PAGELOAD_TIMEOUT` tune timeouts. They are not in 20250130.

---

## 7. PhoneInfoga

### 1. Identity
- Credited: **sundowndev** (GitHub display name "Raphaël").
- License: **GPL-3.0**.
- Repo: https://github.com/sundowndev/phoneinfoga

### 2. Version and maintenance
- Latest release **v2.11.0**, **2024-02-21** (https://github.com/sundowndev/phoneinfoga/releases/tag/v2.11.0).
- The README states: **"This project is stable but unmaintained. Upcoming bugs won't be fixed and repository could be archived at any time."** (https://github.com/sundowndev/phoneinfoga/blob/master/README.md)
- 2026 commits: 4 in total (a README status note in January, and test-only commits on 2026-08-25). There have been no functional changes since 2024.

### 3. Install
- Go binary. Release assets are **tar.gz for every OS, Windows included**:

| OS | x86_64 | arm64 |
|---|---|---|
| Windows | `phoneinfoga_Windows_x86_64.tar.gz` | `phoneinfoga_Windows_arm64.tar.gz` |
| macOS | `phoneinfoga_Darwin_x86_64.tar.gz` | `phoneinfoga_Darwin_arm64.tar.gz` |
| Linux | `phoneinfoga_Linux_x86_64.tar.gz` | `phoneinfoga_Linux_arm64.tar.gz` |

- There are also i386, armv6 and armv7 builds, including odd **Windows_armv6/armv7** ones.
- **Exe path:** the archive root contains **only `phoneinfoga.exe`** (or `phoneinfoga`). I verified this by listing Windows_x86_64.
- **Checksums:** `phoneinfoga_checksums.txt` (sha256) plus **`phoneinfoga_checksums.txt.gpg`** (signature).
- Other routes: Homebrew `phoneinfoga`; Docker `sundowndev/phoneinfoga` (docs/getting-started/install.md).

### 4. Windows
- Native binary. The maintainer says it "is natively compatible with windows" (issue #1253).
- Open issues: #1181 "Not working for windows 11" and #1253, plus closed #1369, all reporting "This app can't run on your PC". These look like wrong-arch downloads (the maintainer asks "are you sure you selected the right architecture?"). **Make sure your CLI picks `Windows_x86_64` or `Windows_arm64`, never armv6 or armv7.**
- Windows 10+ includes `tar.exe` for extraction.

### 5. Machine-readable output
- **The CLI has no JSON output.** `scan` always uses console output; the `-o/--output` flags are commented out in the source (https://github.com/sundowndev/phoneinfoga/blob/v2.11.0/cmd/scan.go; lib/output/output.go has only `Console`).
- CLI: `phoneinfoga scan -n "+14155550123" [-D googlesearch] [--env-file FILE]`. The output is `Results for <scanner>` blocks of `Key: value`, then `N scanner(s) succeeded`.
- **For JSON, use the REST API:** `phoneinfoga serve --no-client -p 5000`, then:
  - `POST /api/v2/scanners/{local|numverify|googlesearch|googlecse|ovh}/run` with body `{"number":"14155550123","options":{}}`, which returns `{"result":{...}}`
  - `GET /api/v2/scanners`
  - `POST /api/v2/numbers`
  - Sources: web/server.go and web/v2/api/server; handlers/scanners.go `RunScannerInput`. The number must be digits only.
- Colour: fatih/color. It auto-disables when stdout is not a TTY or `NO_COLOR` is set. That is library behaviour and I did not verify it in this repo.

### 6. Proxy
- **No proxy flag.** Scanners use Go's default HTTP client: `http.Get` in suppliers/ovh.go and `&http.Client{}` in suppliers/numverify.go. That client uses `ProxyFromEnvironment`, so **`HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` are honoured**, and `socks5://` env URLs work in Go.

### 7. Opsec
- **Passive. Nothing contacts the phone or its owner.**
  - `local`: offline parsing.
  - `numverify`: sends the number to apilayer.
  - `googlesearch`: **only generates Google dork URLs**, with no requests (docs/getting-started/scanners.md).
  - `googlecse`: sends the number to the Google Custom Search API.
  - `ovh`: requests OVH's `detailedZones?country=<CC>`, sending only the country code (suppliers/ovh.go).

### 8. API keys
- Keys are env vars only, or a `.env` file: `NUMVERIFY_API_KEY` (apilayer), `GOOGLECSE_CX`, `GOOGLE_API_KEY`, and the optional `GOOGLECSE_MAX_RESULTS` (default 10, max 100).
- **`.env` in the CWD is loaded automatically**; `--env-file` overrides it (scanners.md; cmd/scan.go `godotenv.Load`).
- Scanners without credentials are skipped.

### 9. Subprocess gotchas
- A stray `.env` in the CWD is loaded, so run it in an isolated temp dir.
- `serve` binds to **all interfaces** (`fmt.Sprintf(":%d", port)` in cmd/serve.go). On Windows this triggers a Defender Firewall prompt and exposes the API on the LAN. There is no bind-address flag, so firewall it or use the CLI.
- Exit code 1 on an invalid number or error (`exitWithError`). Scanner errors are printed in the output while the exit code is still 0.
- The project is frozen, so API breakage from numverify/apilayer or Google will not be fixed.

---

## 8. ExifTool

### 1. Identity
- Credited: **Phil Harvey** ("Copyright 2003-2026, Phil Harvey"; README and the POD in `exiftool`).
- **License:** "free software; you can redistribute it and/or modify it under the **same terms as Perl itself** (either the Perl Artistic License or GPL)" (https://github.com/exiftool/exiftool/blob/master/README; META.json `"license": ["perl_5"]`).
  - SPDX: **`Artistic-1.0-Perl OR GPL-1.0-or-later`**.
  - **Discrepancy:** the GitHub mirror's `LICENSE` file is GPL-3.0 text, so GitHub reports "GPL-3.0". Use the README/META terms.
- Repo/site: https://exiftool.org/ ; mirror https://github.com/exiftool/exiftool

### 2. Version and maintenance
- Latest **13.67**, released **2026-12-08** (https://exiftool.org/ver.txt; https://exiftool.org/history.html "Dec. 8, 2026 - Version 13.67"). 13.66 came out Dec 6 and 13.65 on Dec 3.
- Very active. **GitHub has tags but no Releases** (`/releases/latest` returns 404); downloads come from exiftool.org through SourceForge.

### 3. Install
- Assets per https://exiftool.org/ (links point to `https://sourceforge.net/projects/exiftool/files/<name>/download`):
  - **Windows:** `exiftool-13.67_64.zip` (x64) and `exiftool-13.67_32.zip`. There is **no native Windows arm64** build; the x64 build runs under emulation.
    - Zip layout (verified by listing): `exiftool-13.67_64/exiftool(-k).exe`, `exiftool-13.67_64/exiftool_files/` (bundled Perl 5.32 DLLs and libs), and `README.txt`.
    - **You must rename `exiftool(-k).exe` to `exiftool.exe`.** The `(-k)` in the filename makes it pause for a keypress before exiting, so a subprocess would hang. **Keep `exiftool_files/` next to the exe** (https://exiftool.org/install.html).
  - **macOS:** `ExifTool-13.67.pkg`, which installs into `/usr/local/bin` and needs admin. Alternatively use the Perl tarball with the system perl; it is arch-independent.
  - **Linux/any:** `Image-ExifTool-13.67.tar.gz`, a full Perl distribution that runs `./exiftool` in place and needs Perl ≥5.004 (README).
- **Checksums:** `https://exiftool.org/checksums.txt`, also versioned as `checksums-13.67.txt`, with SHA2-256, SHA1 and MD5 for all four files. I verified that the downloaded `exiftool-13.67_64.zip` SHA-256 `659efe69…0d182` matches.
- Old versions drop off the front page quickly, so pin via the SourceForge file URL.

### 4. Windows
- Native through the bundled-Perl exe.
- For Unicode file names, pass `-charset filename=utf8`, ideally with names in a UTF-8 `-@` argfile (POD "WINDOWS UNICODE FILE NAMES").

### 5. Machine-readable output
- `exiftool -config "" -j -G1 -a -s -n -q -m -charset filename=utf8 -- FILE`
- Output is a JSON array with one object per file, in the form `[{"SourceFile":"…","EXIF:Make":"…","Composite:GPSLatitude":…}]`. `-G` adds group prefixes, `-n` gives numeric values, and `-struct` keeps XMP structures (POD `-j`).
- `-csv` also exists. JSON is always UTF-8. `-b` adds base64 binary.
- Quiet: `-q` hides informational messages; `-q -q` also hides warnings. Combine with `-m` to downgrade minor errors.
- No colour or banner. **Never pass `-k`** (pause).

### 6. Proxy
- Not applicable: **no network access**. It reads local files only; you can pipe in data, e.g. `curl … | exiftool -fast -`.

### 7. Opsec
- Fully offline/local. **Passive.**

### 8. API keys
- None.

### 9. Subprocess gotchas
- It auto-loads `~/.ExifTool_config` (or `$EXIFTOOL_HOME`). Use **`-config ""`**, which must be the first argument, to disable it for reproducible output (POD `-config`).
- Exit codes: **0 success, 1 error, 2 all files failed an `-if` condition** (POD "EXIT STATUS").
- For many files, `-stay_open True -@ -` avoids per-call Perl start-up cost.
- It parses untrusted files, so keep it current. CVE-2021-22204 (DjVu RCE) affected versions before 12.24.

---

## Summary table

| Tool | Version (date) | License (SPDX) | Install | Windows | JSON/structured flag | Proxy | Passive/active notes |
|---|---|---|---|---|---|---|---|
| Sherlock | v0.16.2 (2026-09-08) | MIT | `pipx install sherlock-project` → `sherlock`; Py >=3.9,<4 | Native (3.14t: pandas build fails, PR #3254) | **No JSON**; `--csv` → `<user>.csv` in CWD; `--no-color` | `--proxy` http/https/socks5(h); env honoured (requests); update/manifest fetches ignore `--proxy` | Passive (third-party profile URLs). Always calls the GitHub update API |
| Maigret | v0.6.7 (2026-11-21) | MIT | `pip install maigret` → `maigret`; Py >=3.10,<4; Windows `maigret_standalone.exe` (no checksums) | Native + standalone exe | `-J ndjson -fo DIR` → `DIR/report_<user>_ndjson.json` (file only); `--no-color --no-progressbar` | `--proxy` http/socks4/socks5(h); env honoured (aiohttp trust_env) | Passive; recursion on by default (`--no-recursion`); `--with-domains` DNS leak; always creates `./reports` |
| Holehe | 1.61 on PyPI (2022-07-21); no GH releases | GPL-3.0 | `pip install holehe` → `holehe`; no python_requires | Nominal; open install/run issues | **No JSON**; `-C` CSV in CWD (exits 1, crashes if any module errors) | No flag; env honoured (httpx trust_env) | **Semi-active**: hits register/login/reset endpoints; author says no alerts (#12); use `-NP`. **Unmaintained since 2024; self-pip-upgrades on start** |
| theHarvester | 4.11.1 (2026-06-03); master +621 commits | GPL-2.0-only | Git tag + `uv sync` → `theHarvester`; Py >=3.12 (master >=3.14); **PyPI name is a stale 0.0.1** | Native (winloop); `--screenshot` broken on Windows in 4.11.1 | `-f NAME` → `NAME.json` + `.xml` (file only); `-q` partial; banner always | `-p` + `~/.theHarvester/proxies.yaml`; env **not** honoured | P0 sources passive; `-r -n -c` DNS-only; `-t --screenshot -a` active; **`-b all` includes shodanInternetDB/criminalip in 4.11.1, so not purely passive** |
| subfinder | v2.17.0 (2026-10-08) | MIT | Zip per OS (`windows/macOS/linux` × `amd64/arm64`), exe at root; `subfinder_2.17.0_checksums.txt` | Native static | `-oJ -silent -nc -duc` → JSONL on stdout `{host,input,source}` | `-proxy` http/https/socks5; env **not** honoured | Passive by default; `-nW`/`-oI` resolve via public DNS |
| dnstwist | 20250130 (2025-01-30); no 2026 commits | Apache-2.0 | `pip install dnstwist[full]` → `dnstwist` (py-tlsh needs a compiler on Windows) | Native | `--format json` to stdout (empty output if none); `-o` fails if file exists | No flag; env only for `--lsh`/`--phash` HTTP; DNS/WHOIS/SMTP/banners unproxied | Default and `--registered` both resolve all permutations **and the original** (DNS-only); `-b`, `--lsh`, `--phash` contact the target's own web/mail; `--format list` is offline |
| PhoneInfoga | v2.11.0 (2024-02-21) | GPL-3.0 | tar.gz per OS (incl. Windows), exe at root; `phoneinfoga_checksums.txt` + `.gpg` | Native (avoid Windows armv6/7 assets) | **No CLI JSON**; JSON only via `serve` REST `POST /api/v2/scanners/{name}/run` (binds all interfaces) | No flag; env honoured (Go default client) | Passive (numverify, Google CSE, OVH country-code only; googlesearch only builds URLs). **README: "stable but unmaintained"** |
| ExifTool | 13.67 (2026-12-08) | Artistic-1.0-Perl OR GPL-1.0-or-later (GitHub mislabels as GPL-3.0) | Windows `exiftool-13.67_64.zip` (rename `exiftool(-k).exe`, keep `exiftool_files/`); macOS .pkg; Perl tar.gz; `checksums.txt` | Native (x64/x86; no arm64 build) | `-j -G1 -n -q -m -config ""` → JSON array on stdout | N/A (offline) | Local only |

## Cross-cutting notes for the manifest
- **CWD side effects:** Sherlock (CSV/TXT), Maigret (`./reports` always, `./settings.json` read), Holehe (CSV), theHarvester (`-f`), PhoneInfoga (`./.env` read) and dnstwist (`-o`). Run every tool in a fresh temp working directory.
- **Home-dir side effects:** Maigret `~/.maigret/`; theHarvester `~/.theHarvester/` and `~/.local/share/theHarvester/stash.sqlite`; subfinder `%AppData%\subfinder\` (or the OS equivalent); ExifTool reads `~/.ExifTool_config`.
- **Startup network calls that bypass tool proxy flags:**
  - Sherlock: GitHub API, data.sherlockproject.xyz, raw.githubusercontent.
  - Holehe: PyPI, plus a possible pip self-upgrade.
  - subfinder: ProjectDiscovery update check unless `-duc`.
  - Maigret's DB update does use `--proxy`.
- **No native JSON to stdout** for Sherlock, Holehe, theHarvester and PhoneInfoga, so the wrapper must parse CSV, files or the console. Maigret and theHarvester write JSON files only.
- **GPL tools** (Holehe, theHarvester, PhoneInfoga, and ExifTool under its GPL option): invoking them as separate subprocesses is generally treated as aggregation, not a derivative work. If you **redistribute** the binaries or sources with your CLI, ship the licence text and a source offer. Downloading at install time avoids most of that.
