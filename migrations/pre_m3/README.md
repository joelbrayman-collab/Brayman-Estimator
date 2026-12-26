# PRE-M3-1 (isolated, not in the migration chain)

`pre_m3_1_signing_source.py` is the M3 revision for the three-way signing source. It is NOT under `migrations/versions`, so
`flask db upgrade` never runs it. It is exercised only by `tests/test_v2_pre_m3_1_signing_source_rehearsal.py`, on a
disposable synthetic SQLite database built from the current models.

Parked until the Owner approves wave M3 (and a verified backup exists): the table rebuild of `signing_requests` on any hosted
database. Nothing hosted is changed by this directory.
