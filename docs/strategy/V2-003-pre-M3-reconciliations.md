# V2-003: the two reconciliations that must be settled before migration wave M3

Status: design record on `v2/integration` (23 Dec 2026). No model or migration change is made here. Both items wait for
Owner migration approval of the wave they belong to (M1 for consent ownership, M3 for the signing source). Register rows:
V2-003 pre-M3 (see `V2-execution-register.csv`, rows tagged `pre-M3`).

## 1. Quick Quotes must be signable before any project or service work order exists

Baseline (`d37aafe8`): `SigningRequest.project_id` is non-nullable and `document_family` is a closed list that already
includes `QUOTATION` (`quotation_signing.py`). A strict two-way rule `(project_id) XOR (service_work_order_id)` on
`signing_requests` therefore cannot hold a Quick Quote: at signing time a Quick Quote has neither.

Decision to put to Devin and the Owner (it follows his clarification 2 in the disposition, which already puts
`SigningRequest.project_id` in the M3 wave):

- `signing_requests` gets a third optional source, `quick_quote_id`, and the check becomes **exactly one of**
  `project_id`, `service_work_order_id`, `quick_quote_id` for the families that need a source.
- Same-organisation validation is made through the parent (`quick_quotes.organization_id`), never inferred from
  the first organisation.
- A quotation signed on a Quick Quote keeps its own frozen bytes and hash. Conversion to a project or service work
  order later *links* the signed quote to the new job (a link row), and the original signing request is never edited.
- The job-only tables keep the strict two-way rule from the disposition. Only `signing_requests` takes the three-way
  rule, because it is the one record that is legitimately signed before a job exists.

Code that can be built now with no schema change: a `SigningSource` value object (`kind`, `id`, `organization_id`)
that `quotation_signing`, `internal_approval` and `signing.py` accept instead of a bare `project_id`, with the
project case behaving exactly as today. That lets the Quick Quote service be built and tested against an in-memory
source before M3.

## 2. `SigningConsentVersion` has no owner

Baseline: `signing_consent_versions` is global, unique on `version_code`, with `authority_class` in
`SYNTHETIC_UAT`/`PRODUCTION`. Every consent text in it is Brayman wording
(`ensure_brayman_change_order_consent_version`, `CONSENT-BRAYMAN-...`). A second company must never sign under
Brayman's legal text or have its own text visible to others.

Decision to put to Devin and the Owner (M1 wave):

- Add `organization_id` (nullable) to `signing_consent_versions`. `NULL` means a platform-owned text
  (the synthetic training consent only). The three existing Brayman rows are backfilled by an explicit mapping to the
  Brayman organisation, not by "the first organisation". Anything not mapped stays quarantined and unusable.
- Uniqueness becomes `(organization_id, version_code)`.
- `signing._pin_consent` refuses a consent whose organisation differs from the signing request's organisation
  (platform-owned texts are allowed only for `SYNTHETIC_UAT`).
- A new company has no `PRODUCTION` consent until its owner accepts one; sending is blocked with plain corrective
  guidance, matching the existing "missing verified sender" behaviour. No Brayman text is copied for another company.
- Counsel approval of any non-Brayman wording is an Owner/commercial condition, not a development one. It is recorded
  in the register as an external dependency.

Code that can be built now with no schema change: the organisation check in `_pin_consent` driven by an
`owner_organization_id` resolver that today returns the Brayman organisation for every existing row, with tests for
cross-organisation refusal.

## Migration approval requested (one decision, no new strategy)

| Wave | Needed for this record |
| --- | --- |
| M1 | `signing_consent_versions.organization_id`, new unique key, explicit Brayman backfill |
| M3 | `signing_requests.quick_quote_id`, `service_work_order_id`, nullable `project_id`, three-way check |
