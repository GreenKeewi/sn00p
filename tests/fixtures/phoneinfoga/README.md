# PhoneInfoga fixture

`stdout.txt` comes from one run of PhoneInfoga v2.11.0 (`phoneinfoga_Windows_x86_64.tar.gz`)
on Windows. The run went through trawl's runner: `phoneinfoga scan -n +14155552671`. The number
is the fictional 555 example number from PhoneInfoga's `docs/resources/formatting.md`. No API keys were set,
so only the `local` and `googlesearch` scanners ran. Neither one sends a request.

The output is hand-trimmed from 45 Google dork URLs to 6: the first two "Social media" URLs and
the first URL from each other category. The remaining lines are as recorded.
