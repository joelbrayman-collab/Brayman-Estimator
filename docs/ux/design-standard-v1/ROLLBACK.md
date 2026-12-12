# Design Standard V1 — rollback policy and procedure

Decision (owner, 12 Dec 2026): there are no duplicate legacy templates and no second version of the application.
`?ds=0` and `DESIGN_SYSTEM_V1 = False` remain only as a CSS and shell diagnostic for comparing the previous look. They are
not a rollback mechanism and must not be described as one.

## Full rollback = redeploy the previous verified stable release
1. Identify the last verified stable release: the commit that was live before the Design Standard V1 merge (at the time of
   writing, `main` at `5b8907b`, recorded in PROJECT/PROJECT_STATUS.md). Record the tag or commit in the release notes
   before each Practice and Production deployment.
2. Practice first, then Production (only with explicit owner approval): in Render, redeploy that commit (Deploys, select the
   previous successful deploy, Redeploy / Rollback), or revert the merge commit on `main` and let the normal deploy run.
   Only Devin merges, deploys and changes Render.
3. Confirm the rollback: the deploy log shows the expected commit; sign in; Home shows the previous shell; /healthz is OK;
   the release smoke test passes.

## Why this is safe (verified 12 Dec 2026 against `main...feature/design-standard-v1-foundation`)
- The branch changes no model, migration, configuration, requirements or deployment file. The only non-presentation
  application files touched are `app/routes/main.py` (read-only My Projects data for Home) and `app/routes/projects.py`
  (read-only Next action lookup for the register). Redeploying the previous release therefore needs no database
  change in either direction, and no data written by the new code depends on the new release.
- Field Crew, Supplier Hub, signing, sign-in and Training Centre templates do not extend `base.html` in Stage 1 and are
  unchanged.

## Not yet verified (open until Devin performs it on Practice)
- An actual redeploy of the previous release on Practice, and the post-rollback checks in step 3. The procedure above is
  the one to rehearse before the Production deployment; record the result here.
