# Holehe fixtures

`recorded_results.csv` and `recorded_stdout.txt` come from one run of Holehe 1.61 (PyPI) on
Windows. The run went through trawl's runner in the passive default mode:
`holehe --only-used --no-color --no-clear -C -T 10 -NP -- test@example.com`. Holehe checked 117
sites and wrote `holehe_<timestamp>_test@example.com_results.csv`. It found no site using the
address: 116 of its 118 rows say rate limited or errored (`diigo` is listed twice), and 2 say "not used". The CSV is trimmed to the
header and 11 of those rows. Row contents are as recorded (line endings may differ).

`used_results.csv` is **edited**. It is `recorded_results.csv` with three rows changed to
`exists=True` and one `mail_ru` row added, because the recorded run found no accounts. Their values follow the shapes that
the Holehe 1.61 module code produces:

- `github` and `protonmail` (the creation date sits in `others`).
- `gravatar`. `modules/cms/gravatar.py` writes `FullName` as `"<name> / <profile URL>"`.
- `mail_ru`, a password-recovery module that only runs in active mode. It joins masked recovery
  emails and phones with `", "`.

All names, addresses and numbers in these rows are fictional.
