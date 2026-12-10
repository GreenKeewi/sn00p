# theHarvester fixture

Recorded 2026-12-09 on Windows with theHarvester 4.11.1 (installed by `trawl tools install
theHarvester`), run once on `example.com` with the manifest's passive `default` mode
(`-d example.com -q -f theharvester -b certspotter,commoncrawl,crtsh,hackertarget,otx,rapiddns,robtex,subdomaincenter,thc,urlscan,waybackarchive`).
`theharvester.json` is the `-f` output file, trimmed from 10,485 hosts and 25 IPs to a handful.
Hosts that looked like personal names were left out. No emails were returned for example.com.
Some sources return `host:ip` pairs even without `-r`, as kept here.
