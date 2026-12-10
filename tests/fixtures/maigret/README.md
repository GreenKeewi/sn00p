# Maigret fixture

Recorded on Windows on 2026-12-10 with Maigret 0.6.7 (`maigret` from PyPI, installed
by `trawl tools install maigret`) in an empty directory:
`maigret --no-color --no-progressbar --no-recursion --no-autoupdate --timeout 15
--top-sites 50 -J ndjson -fo . -- torvalds` (the manifest's flags with a shorter
timeout and site count, to keep the recording short). The run reported 19 claimed
sites. Most of them carried profile details of unrelated people who happen to use the
same username, so `report_torvalds_ndjson.json` keeps four lines unchanged: GitHub
(Linus Torvalds' public profile) and three records without extracted details
(GitHubGist, Tumblr, Bit.ly).
