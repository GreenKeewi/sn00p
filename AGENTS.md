# Drive sn00p from the command line

sn00p runs existing open-source OSINT tools as subprocesses.
It saves what those tools return in a subject folder, with sources and reasons for each match.
You review findings and choose which leads to follow.

## Install

Use the Windows, macOS, or Linux installer in the [README](README.md#install).
Install any needed tools ahead of time using the Tools commands in the README. Subject commands
use installed tools and report missing tools as skipped. They run without prompts.

## Rules

- Keep checks passive by default. Turn on active mode only at the user's explicit request.
- Add a lead only at the user's explicit request. Reading leads never runs tools.
- Honor the configured proxy. Tools that cannot use it are skipped.
- Treat results as leads to verify. A match score is evidence for review. Set a verdict only
  when the user supplies it.
- Credit the tools and sites behind each result. The reports include those credits.
- Never target a private individual without a lawful purpose supplied by the user.

## Commands and JSON

Use the folder returned by `new` or `list` as `DIR`. Quote paths and values that contain spaces.
Every command below prints one JSON object to stdout with `--json`. Without it, commands
print text. Warnings go to stderr. Examples use fictional data and illustrative IDs.

```text
sn00p subject new "Jordan Lee" --json
{"dir":"/cases/jordan-lee"}

sn00p subject list --json
{"subjects":[{"dir":"/cases/jordan-lee","label":"Jordan Lee","fact_count":0,"finding_count":0,"updated_at":"2026-12-10T12:00:00+00:00"}]}

sn00p subject show DIR --json
{"dir":"/cases/jordan-lee","id":"a1b2c3d4","label":"Jordan Lee","active":false,"created_at":"2026-12-10T12:00:00+00:00","schema_version":1,"facts":[],"findings":[],"leads":[],"runs":[]}

sn00p subject delete DIR --yes --json
{"deleted":"/cases/jordan-lee","method":"trash"}

sn00p subject add-fact DIR name "Jordan Lee" --no-run --json
{"fact":{"id":"abcd1234","kind":"name","value":"Jordan Lee","source":"user","from_finding":null,"added_at":"2026-12-10T12:01:00+00:00"},"run":null}

sn00p subject remove-fact DIR abcd1234 --json
{"removed_fact_id":"abcd1234"}

sn00p subject verdict DIR a1b2c3d4e5f6 confirmed --json
{"finding_id":"a1b2c3d4e5f6","verdict":"confirmed"}

sn00p subject leads DIR --json
{"leads":[{"kind":"email","value":"jordan@example.com","from_finding":"a1b2c3d4e5f6","from_level":"possible"}]}

sn00p subject add-lead DIR email jordan@example.com --json
{"fact":{"id":"bcde2345","kind":"email","value":"jordan@example.com","source":"lead","from_finding":"a1b2c3d4e5f6","added_at":"2026-12-10T12:02:00+00:00"},"run":{"id":"20261210-120200-abcd1234","fact_id":"bcde2345","started_at":"2026-12-10T12:02:00+00:00","finished_at":"2026-12-10T12:02:00+00:00","statuses":[],"proxy_used":false,"interrupted":false,"raw_dir":"runs/20261210-120200-abcd1234/raw"}}

sn00p subject active DIR off --json
{"active":false}

sn00p subject report DIR --json
{"paths":{"json":"/cases/jordan-lee/report.json","html":"/cases/jordan-lee/report.html","md":"/cases/jordan-lee/report.md"}}
```

- `add-fact DIR KIND VALUE` saves the fact and runs its installed tools by default.
  Use `--no-run` to save it without a run. `run` is then null. Adding an existing
  fact returns its original ID and runs it again unless you pass `--no-run`.
- Fact kinds include `name`, `username`, `email`, `phone`, `domain`, `url`, `ip`,
  `file`, `company`, `crypto`, `location`, and `vehicle`.
- `remove-fact` keeps previous findings and runs. It removes the fact from match evidence.
- `delete` moves a subject folder to the system trash. Delete only when the user asks.
  Use `--yes` with `--json`. Use `--permanent` only with the user's approval to delete
  for good if the trash is unavailable. In that case, `method` is `"deleted"`.
- `verdict` accepts `confirmed`, `rejected`, and `unreviewed`.
- `add-lead` takes the exact kind and value returned by `leads`. It saves the
  originating finding ID and runs installed tools for the new fact.
- `active on` warns that some checks contact the target directly. The setting applies
  to future runs in that subject. Active defaults to off.
- `report` rewrites all three reports from the saved subject.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Command completed. Inspect `run.statuses` for individual tool failures or skips. |
| 1 | Command failed, for example because the subject or ID does not exist. |
| 2 | Command syntax error. |
| 130 | Run interrupted. Check the saved subject for partial results. |

For failed subject commands called with `--json`, stdout contains an object with one field,
`{"error":"No subject at /cases/missing. Use sn00p subject list to find it."}`.

## Subject folder

```text
DIR/
  subject.json
  runs/RUN_ID/raw/
  report.json
  report.html
  report.md
```

`subject.json` stores `schema_version`, `sn00p_version`, `id`, `label`, `created_at`,
`active`, `facts`, `findings`, `verdicts` (keyed by finding ID), and `runs`.
Use the commands above to change it. New subjects start with `subject.json`.

- Facts store `id`, `kind`, `value`, `source`, `from_finding`, and `added_at`.
- Findings store `id`, `kind`, `value`, `url`, `confidence`, `sources`, `raw_ref`,
  `attributes`, and `seed_facts`. In `show`, each also has `level` (`strong`, `possible`,
  `unverified`, or null for infrastructure), `reasons`, `evidence` (fact IDs), and
  `verdict`. A missing saved verdict is shown as `unreviewed`.
- Leads are calculated when requested. Each has `kind`, `value`, `from_finding`,
  and `from_level`.
- Runs store `id`, `fact_id`, `started_at`, `finished_at`, `statuses`, `proxy_used`,
  `interrupted`, and `raw_dir`. Each status has `tool`, `state`, `message`, and
  `duration_s`. Raw paths are relative to the subject folder.

`report.json` includes subject metadata, facts, runs, scored findings with verdicts, and
an `infrastructure` object grouped by finding kind. Its scored findings and verdicts omit
rejected entries. `links` has the launcher links. `credits` has source names, authors,
licenses, URLs and kinds. The reports are generated from the subject and can be rewritten.
