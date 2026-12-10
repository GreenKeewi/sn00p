# dnstwist fixture

Recorded 2026-12-09 on Windows with dnstwist 20250130 (plain PyPI install via `trawl tools install
dnstwist`, so no dnspython: only `dns_a` is present), run once with
`--registered --format json example.com`. `stdout.json` keeps the `*original` row and the first
registered domain for each fuzzer (plus the Cyrillic IDN), 13 of 89 rows, re-indented as dnstwist does.
