# Architecture Decision Records

| Attribute | Value |
|-----------|--------|
| Status | Active |
| Updated | 2026-09-17 |

## When an ADR is required

See [platform-governance.md](../platform-governance.md). In short: principles changes, ownership transfers, schema policy, immutability/audit/financial controls, integrations, or material roadmap deviations.

## Status discipline

**Proposed** is not **Accepted**. Citing a Proposed ADR in a module, Feature Gate, or roadmap does not change its status. Implementation still requires Feature Gate + accepted decisions where the ADR itself requires acceptance.

**Accepted in this repository today:** ADR-002 (M003); ADR-017, ADR-018 (Sheet workflow/uniqueness; implemented in M009); ADR-019, ADR-020, **ADR-021** (MONITOR composed commercial baseline and Project Gross Margin; Slice A projection + Slice B Hub **implemented / live-migrated / office-UAT-verified**; [FG-023](../feature-gates/FG-023-monitor-v1-estimated-versus-actual.md) **CLOSED / OPERATIONAL FOR UAT**), ADR-022, ADR-023, ADR-024 (CAR-001 architectural direction); ADR-026, ADR-027 (Scale calibration and coordinate architecture; implemented in M010); ADR-028 (Organization foundation and commercial context; implemented in M011); ADR-029 (Canonical labour task / production standard / calibration lifecycle; architecture accepted; FG-008 **CLOSED / OPERATIONAL FOR UAT**); **ADR-025** (named pricing methods); **ADR-030** (org pricing policy + estimate pricing snapshot); **ADR-005, ADR-006, ADR-007, ADR-009, ADR-011, ADR-031** (FG-010 / M012 take-off foundation **CLOSED / OPERATIONAL FOR UAT**); **ADR-032** (app-managed historical workbook custody; FG-013 **CLOSED / OPERATIONAL FOR UAT**); **ADR-033** (supplier neutrality and Winchester launch-partner channel; **not implemented**); **ADR-034, ADR-035, ADR-036** (Material Catalogue identity, quantity/UOM/requirement boundary, commercial evidence and mapping); **ADR-037, ADR-038, ADR-039** (project location/jurisdiction resolution; Permit Intelligence authority and rules library; permit report snapshot/immutability — architecture accepted; [FG-015](../feature-gates/FG-015-permit-foundation-v1-project-location-jurisdiction-preliminary-permit-profile.md) **CLOSED / OPERATIONAL FOR UAT**; [FG-016](../feature-gates/FG-016-ontario-ottawa-permit-intelligence-poc.md) **CLOSED / OPERATIONAL FOR UAT**). [FG-014](../feature-gates/FG-014-material-catalogue-v1-dimensional-lumber-sheet-goods.md) **CLOSED / OPERATIONAL FOR UAT**. FG-008 / FG-009 / FG-010 / FG-011 / FG-012 / **FG-013 / FG-014 / FG-015 / FG-016 / FG-017 / FG-018** are **CLOSED / OPERATIONAL FOR UAT**. **ADR-040 Accepted** (Organization Brand Profile; [FG-017](../feature-gates/FG-017-organization-brand-profile-v1.md) **CLOSED / OPERATIONAL FOR UAT**). **[ADR-041](ADR-041-user-membership-and-office-authentication.md) Accepted** (User / membership / office authentication; [FG-018](../feature-gates/FG-018-organization-authentication-actor-identity-and-membership-v1.md) **CLOSED / OPERATIONAL FOR UAT**; [FG-019](../feature-gates/FG-019-shared-api-foundation-v1.md) **CLOSED / OPERATIONAL FOR UAT**; 2026-09-17 Decision 4 **narrowly amended** — job-title RBAC remains rejected; membership access domains permitted; seam [company-management-access-domain-seam.md](../architecture/company-management-access-domain-seam.md) **DEFINED / NOT IMPLEMENTATION-AUTHORIZED**). **[ADR-042](ADR-042-build-field-evidence-and-iphone-first-capture.md) Accepted** (BUILD field evidence / dual-surface / original custody; [FG-020](../feature-gates/FG-020-build-field-capture-v1-project-field-observation-foundation.md) **CLOSED / OPERATIONAL FOR UAT**). **[ADR-043](ADR-043-field-web-capture-reliability-local-pending-and-idempotent-replay.md) Accepted** (Field Web capture reliability / IndexedDB pending hold / idempotent replay; [FG-021](../feature-gates/FG-021-field-web-v1-today-and-capture.md) **CLOSED**; SESSION-EXPIRY RECOVERY **DEFERRED / NOT YET EXERCISED**). **[ADR-044](ADR-044-costing-approval-snapshot-ownership-and-pricing-consumption-boundary.md) Accepted** (costing approval / snapshot ownership / Pricing consumption; [FG-027](../feature-gates/FG-027-automated-costing-and-human-cost-approval-v1.md) **CLOSED / OPERATIONAL FOR UAT**). **[ADR-045](ADR-045-calibraytai-product-identity-and-former-name-preservation.md) Accepted** (CalibraytAI product identity; [FG-028](../feature-gates/FG-028-calibai-to-calibraytai-product-identity-transition.md) **CLOSED / OPERATIONAL FOR UAT**). **[ADR-046](ADR-046-supplier-neutral-material-requirement-and-supplier-mapping-boundary.md) Accepted** (V1-03 MaterialRequirement / mapping boundary; [FG-029](../feature-gates/FG-029-bmr-supplier-workflow-v1.md) **CLOSED / OPERATIONAL FOR UAT**). **[ADR-047](ADR-047-supplier-identity-authentication-and-access-isolation.md) Accepted** (supplier named-user isolation architecture; [FG-030](../feature-gates/FG-030-supplier-identity-authentication-and-access-isolation.md) **NOT IMPLEMENTATION-AUTHORIZED**). **[ADR-048](ADR-048-scope-delivery-make-buy-and-procurement-routing-ownership-boundary.md) Accepted** (scope delivery / make-buy / procurement routing ownership; [FG-031](../feature-gates/FG-031-scope-delivery-make-buy-procurement-routing-v1.md) **CLOSED / OPERATIONAL FOR UAT**). **[ADR-049](ADR-049-quickbooks-ready-output-ownership-and-snapshot.md) Accepted** (QuickBooks-ready package ownership / freeze / human-entry; [FG-032](../feature-gates/FG-032-quickbooks-ready-output-entry-v1.md) Slices A+B and Slice C **LIVE-MIGRATED / BOUNDED OFFICE UAT PASS / OPERATIONAL FOR UAT**; gate **CLOSED / OPERATIONAL FOR UAT**; V1-05 **COMPLETE**). **[ADR-050](ADR-050-north-american-legal-content-library-ownership.md) Accepted** (North American legal-content library ownership / fail-closed; [FG-024](../feature-gates/FG-024-north-american-contract-intelligence-and-legal-content-lifecycle.md) Slice A **CLOSED / OPERATIONAL FOR UAT**; live / empty). **[ADR-051](ADR-051-legal-content-source-and-update-lifecycle.md) Accepted** (source-class / candidate-update / Slice B–D boundary; Slice B **CLOSED / OPERATIONAL FOR UAT**; [FG-024](../feature-gates/FG-024-north-american-contract-intelligence-and-legal-content-lifecycle.md) Slice C **CLOSED / OPERATIONAL FOR UAT**; Slice D **NOT AUTHORIZED**). **[ADR-052](ADR-052-account-recovery-and-transactional-email.md) Accepted**. **[ADR-053](ADR-053-project-work-structure-and-closed-operational-learning-loop.md) Accepted** (Project work structure / closed operational loop; [FG-035](../feature-gates/FG-035-project-work-structure-time-schedule-performance-learn.md) **OPEN / PARTIAL**; TAX/WBS **IMPLEMENTED**). **ADR-008 remains Proposed** (supplier price snapshotting; not accepted with Material Catalogue identity; not accepted from V1-02 / FG-027; not accepted from V1-03 / FG-029). **ADR-010 remains Proposed** (real external AI provider not authorized). Bulk supplier catalogue onboarding is a **future pin only** (not a Feature Gate).

## Process

1. Copy [ADR-000-template.md](ADR-000-template.md) to `ADR-NNN-short-title.md`
2. Set Status to Proposed → Accepted / Rejected / Superseded
3. Obtain Joel approval for Accepted decisions
4. Link from module docs, architecture.md, feature gates, and chat-workflow-log

## Index

### Proposals (Milestone 002–003)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-001](ADR-001-proposal-snapshot-ownership.md) | Proposal Snapshot Ownership | Proposed |
| [ADR-002](ADR-002-accepted-proposal-immutability.md) | Accepted Proposal Immutability | **Accepted** (M003) |
| [ADR-003](ADR-003-optional-crm-foreign-keys.md) | Optional CRM Foreign Keys on Proposals | Proposed |
| [ADR-004](ADR-004-proposal-acceptance-workflow.md) | Proposal Acceptance Workflow | Proposed |

### Plan Intelligence / Document Intelligence (Milestone 004–007)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-005](ADR-005-ai-takeoff-traceability.md) | AI Take-Off Source Traceability | **Accepted** (2026-08-29; FG-010 / M012; citations on run/candidate/package; estimate-line links Phase D) |
| [ADR-006](ADR-006-human-approval-before-estimate-insertion.md) | Human Approval Before Estimate Insertion | **Accepted** (2026-08-29; FG-010 / M012; package approval does **not** authorize EstimateVersion insert) |
| [ADR-007](ADR-007-plan-and-estimate-version-ownership.md) | Plan and Estimate Version Ownership | **Accepted** (2026-08-29; FG-010 / M012; approved `TakeoffPackage` is the take-off version) |
| [ADR-009](ADR-009-pdf-first-versus-cad-first.md) | PDF-First versus CAD-First Ingestion | **Accepted** (2026-08-29; FG-010 / M012; CAD deferred, not prohibited forever) |
| [ADR-011](ADR-011-ai-confidence-threshold-policy.md) | AI Confidence Threshold Policy | **Accepted** (2026-08-29; FG-010 / M012; advisory only; no silent auto-approve) |
| [ADR-010](ADR-010-build-versus-buy-document-processing.md) | Build versus Buy for CAD and Document Processing | **Proposed** (real external AI provider **not authorized**) |
| [ADR-012](ADR-012-plan-document-version-ownership.md) | Plan Document Version Ownership | Proposed |
| [ADR-013](ADR-013-document-intelligence-layer-boundary.md) | Document Intelligence Layer Boundary | Proposed |
| [ADR-014](ADR-014-sheet-identity-and-page-mapping.md) | Sheet Identity and Page Mapping | Proposed |
| [ADR-015](ADR-015-extracted-metadata-ownership-and-provenance.md) | Extracted Metadata Ownership and Provenance | Proposed |
| [ADR-016](ADR-016-document-intelligence-search-strategy.md) | Document Intelligence Search Strategy | Proposed |

### Sheet Intelligence (Milestone 008 — architecture only)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-017](ADR-017-sheet-metadata-suggestion-and-review-workflow.md) | Sheet Metadata Suggestion and Review Workflow | **Accepted** (2026-08-28; FG-004; implemented in M009) |
| [ADR-018](ADR-018-sheet-uniqueness-duplicates-and-supersession.md) | Sheet Uniqueness, Duplicates, and Supersession | **Accepted** (2026-08-28; FG-004; implemented in M009) |

### Scale Calibration & Measurement (Milestone 010)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-026](ADR-026-scale-ownership-and-calibration-provenance.md) | Scale Ownership, Multi-Scale Viewports, and Calibration Provenance | **Accepted** (2026-08-28; FG-005; implemented in M010) |
| [ADR-027](ADR-027-pdf-rendering-and-normalized-coordinate-system.md) | PDF Rendering and Normalized Document Coordinate System | **Accepted** (2026-08-28; FG-005; implemented in M010) |

### AI Take-off / Quantity Extraction (Milestone 012 — operational for UAT)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-031](ADR-031-versioned-extraction-run-takeoff-package-and-candidate-provenance.md) | Versioned Extraction Run, Reviewed Take-off Package, and Candidate Provenance | **Accepted** (2026-08-29; FG-010 / M012 **LIVE-MIGRATED / UAT-SMOKE-VERIFIED**; real external AI provider **not authorized**) |

### Supplier (strategic)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-008](ADR-008-supplier-price-snapshotting.md) | Supplier Price Snapshotting | **Proposed** (unchanged). [ADR-056](ADR-056-approved-contractor-cost-estimate-costing-snapshot.md) is the accepted narrow successor. |
| [ADR-056](ADR-056-approved-contractor-cost-estimate-costing-snapshot.md) | Approved Contractor Cost into the Estimate Costing Snapshot | **Accepted** (2026-10-06). Migration **`q7d8e9f0a1b2` in git only**. Not applied on the Mac primary. Not applied on hosted. |
| [ADR-057](ADR-057-takeoff-catalogue-categories-and-derived-identities.md) | Takeoff catalogue categories and derived identities | Migration `u1b2c3d4e5f6` applied on hosted 14 Oct 2026 with the V1 takeoff/BMR release (`0edc97f`). |
| [ADR-058](ADR-058-construction-drawing-engine-renderer.md) | Construction drawing engine renderer | **Accepted** (2026-10-14). Migration `v2c3d4e5f6a7` applied with the drawings release. |
| [ADR-059](ADR-059-project-baseline-snapshot-ownership-and-immutability.md) | Project baseline snapshot ownership and immutability | **Accepted** (2026-11-24, Joel; [FG-042](../feature-gates/FG-042-financial-foundation-immutable-baseline-employee-cost-permissions.md)). Migrations `b1f4a9c2d7e3`, `c2a5b8d1e4f6`, `d3b6c9e2f5a7` in git; Practice validation pending. |
| [ADR-060](ADR-060-governed-ai-reasoning-boundary-for-conversational-calibrayt.md) | Governed AI reasoning boundary for conversational CalibraytAI (CAL-AI-GOV-01) | **Proposed** (2026-12-26). Docs only; CAL-CHAT-P1 stays on hold pending acceptance, Feature Gate answers and Rule 7 migration approval. |
| [ADR-033](ADR-033-supplier-neutrality-and-launch-partner-channel.md) | Supplier Neutrality, Dual Relationships, and Winchester Launch-Partner Channel | **Accepted** (2026-08-30; architecture only; supplier integration **not implemented**) |
| [ADR-047](ADR-047-supplier-identity-authentication-and-access-isolation.md) | Supplier Named-User Login, Membership, Sharing, and Cross-Supplier Isolation | **Accepted** (2026-09-09; architecture only; [FG-030](../feature-gates/FG-030-supplier-identity-authentication-and-access-isolation.md) **NOT IMPLEMENTATION-AUTHORIZED**) |

### Material Catalogue (architecture accepted; FG-014 CLOSED / OPERATIONAL FOR UAT)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-034](ADR-034-canonical-material-identity-and-ownership.md) | CalibAi Canonical Material Identity and Ownership | **Accepted** (2026-08-30; [FG-014](../feature-gates/FG-014-material-catalogue-v1-dimensional-lumber-sheet-goods.md) **CLOSED / OPERATIONAL FOR UAT**) |
| [ADR-035](ADR-035-material-quantity-uom-and-requirement-boundary.md) | Material Quantity, UOM, and Requirement Boundary | **Accepted** (2026-08-30; architecture only; MaterialRequirement and Phase D **not** authorized) |
| [ADR-036](ADR-036-material-commercial-evidence-and-supplier-mapping.md) | Material Commercial Evidence Classes and Supplier-Neutral Mapping | **Accepted** (2026-08-30; architecture only; live supplier pricing **not** authorized; ADR-008 remains Proposed) |

### CalibAi / CAR-001 (2026-08-28)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-019](ADR-019-calibai-lifecycle-and-project-hub.md) | CalibAi Lifecycle and Project Hub | **Accepted** (direction; no schema change) |
| [ADR-020](ADR-020-build-module-boundary.md) | BUILD Module Boundary vs Project Controls | **Accepted** (boundary; not implemented) |
| [ADR-021](ADR-021-monitor-commercial-baseline.md) | MONITOR Commercial Baseline and Project Gross Margin | **Accepted** (2026-08-30; Slice A projection + Slice B Hub **implemented / live-migrated / office-UAT-verified**; V1 recon **COMPLETE**; [FG-023](../feature-gates/FG-023-monitor-v1-estimated-versus-actual.md) **CLOSED / OPERATIONAL FOR UAT**) |
| [ADR-022](ADR-022-field-client-and-shared-api.md) | Field Client and Shared API | **Accepted** (direction; no API/mobile code) |
| [ADR-023](ADR-023-field-evidence-provenance.md) | Field Evidence Original vs Derived | **Accepted** (rules; no voice/photo code) |
| [ADR-024](ADR-024-learn-recommendation-boundary.md) | LEARN Recommendation Boundary | **Accepted** (boundary; no ML) |
| [ADR-025](ADR-025-pricing-policy-versus-estimate-markup-stack.md) | Gross-Margin Policy vs Markup Stack | **Accepted** (2026-08-29; dual named methods; FG-009 **IMPLEMENTED / VERIFIED / LIVE-MIGRATED / UAT-SMOKE-VERIFIED**) |

### Organization & Calibration Architecture (Milestone 011)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-028](ADR-028-organization-foundation-and-project-commercial-context.md) | Organization Foundation, Multi-Tenant Boundary, and Project Commercial Context | **Accepted** (2026-08-28; FG-007; implemented in M011) |

### Labour Engine (Phase B — implemented)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-029](ADR-029-canonical-labour-task-production-standard-and-calibration-lifecycle.md) | Canonical Labour Task, Versioned Production Standard, and Evidence-to-Approval Calibration Lifecycle | **Accepted** (2026-08-29; governing FG-008; **CLOSED / OPERATIONAL FOR UAT**; revision `f2c3d4e5f6a7` in chain; **gate-at-close** live head `b4c5d6e7f8a9`) |

### Pricing Engine (FG-009 foundation operational for UAT)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-030](ADR-030-organization-owned-pricing-policy-and-estimate-pricing-snapshot.md) | Organization-Owned Versioned Pricing Policy and Estimate Pricing Snapshot | **Accepted** (2026-08-29; governing FG-009 persistence/resolution/contingency treatment; **CLOSED / OPERATIONAL FOR UAT**; revision `a3b4c5d6e7f8` in chain; **gate-at-close** live head `b4c5d6e7f8a9`) |

### Historical ingestion / calibration onboarding

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-032](ADR-032-app-managed-historical-workbook-storage.md) | App-Managed Immutable Historical Workbook Storage / Source Custody | **Accepted** (2026-08-30; FG-013 **CLOSED / OPERATIONAL FOR UAT**; revision `c5d6e7f8a9b0` **gate-at-close** live current=head; legacy Desktop corpus not moved) |

### Permit Intelligence (architecture accepted; FG-015 closed; FG-016 closed)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-037](ADR-037-project-location-and-jurisdiction-resolution.md) | Project Location and Jurisdiction Resolution Ownership | **Accepted** (2026-08-30; FG-015 civic location + resolver **CLOSED / OPERATIONAL FOR UAT**; **gate-at-close** live current=head `e7f8a9b0c1d2`; reused by FG-016) |
| [ADR-038](ADR-038-permit-intelligence-authority-and-rules-library.md) | Permit Intelligence Authority and Permit Rules Library Provenance | **Accepted** (2026-08-30; FG-015 Pass 1 **CLOSED / OPERATIONAL FOR UAT**; [FG-016](../feature-gates/FG-016-ontario-ottawa-permit-intelligence-poc.md) **CLOSED / OPERATIONAL FOR UAT**; 10 APPROVED Ottawa coach-house rules) |
| [ADR-039](ADR-039-permit-report-snapshot-immutability-and-workflow.md) | Permit Report Snapshot Immutability and Workflow Effect | **Accepted** (2026-08-30; FG-015 preliminary snapshot **CLOSED / OPERATIONAL FOR UAT**; FG-016 substantive report **CLOSED / OPERATIONAL FOR UAT**) |

### Organization Brand Profile (implemented; FG-017 CLOSED / OPERATIONAL FOR UAT)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-040](ADR-040-organization-brand-profile.md) | Organization Brand Profile, Logo Custody, and Issued-Document Brand Snapshots | **Accepted** (2026-08-30; [FG-017](../feature-gates/FG-017-organization-brand-profile-v1.md) **CLOSED / OPERATIONAL FOR UAT**; **gate-at-close** current=head `a9b0c1d2e3f4`) |

### Authentication / actor identity (roadmap item 10 COMPLETE)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-041](ADR-041-user-membership-and-office-authentication.md) | Durable User, Organization Membership, Office Authentication, Session, and Historical Actor Provenance | **Accepted** (2026-08-30; [FG-018](../feature-gates/FG-018-organization-authentication-actor-identity-and-membership-v1.md) **CLOSED / OPERATIONAL FOR UAT**; [FG-019](../feature-gates/FG-019-shared-api-foundation-v1.md) **CLOSED / OPERATIONAL FOR UAT**; 2026-09-17 Decision 4 **narrowly amended**; [company-management-access-domain-seam.md](../architecture/company-management-access-domain-seam.md) **DEFINED / NOT IMPLEMENTATION-AUTHORIZED**) |

### BUILD field evidence (architecture accepted; FG-020 CLOSED / OPERATIONAL FOR UAT)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-042](ADR-042-build-field-evidence-and-iphone-first-capture.md) | BUILD Field Evidence, Original Observation Custody, Desktop Review, and iPhone-First Capture Architecture | **Accepted** (2026-08-31). [FG-020](../feature-gates/FG-020-build-field-capture-v1-project-field-observation-foundation.md) **CLOSED / OPERATIONAL FOR UAT**. Image-only Compatible Renditions **implemented**. Storage-lifecycle pin [build-media-storage-lifecycle.md](../architecture/build-media-storage-lifecycle.md). **Gate-at-close** live current was `c1d2e3f4a5b6`; live head today is `d2e3f4a5b6c7`. |

### Costing approval (Accepted; FG-027 live-migrated / UAT stopped)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-044](ADR-044-costing-approval-snapshot-ownership-and-pricing-consumption-boundary.md) | Costing Approval, Snapshot Ownership, and Pricing Consumption Boundary | **Accepted** (2026-09-08; [FG-027](../feature-gates/FG-027-automated-costing-and-human-cost-approval-v1.md) **CLOSED / OPERATIONAL FOR UAT**; live current = heads `a5b6c7d8e9f0`) |

### Product identity (Accepted; FG-028 CLOSED / OPERATIONAL FOR UAT)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-045](ADR-045-calibraytai-product-identity-and-former-name-preservation.md) | CalibraytAI Product Identity and Former-Name Preservation | **Accepted** (2026-09-09; [FG-028](../feature-gates/FG-028-calibai-to-calibraytai-product-identity-transition.md) **CLOSED / OPERATIONAL FOR UAT**; Field header V2 runtime logo installed; [product-identity.md](../governance/product-identity.md)) |

### V1-03 supplier requirement / mapping boundary (Accepted; FG-029 closed)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-046](ADR-046-supplier-neutral-material-requirement-and-supplier-mapping-boundary.md) | Supplier-Neutral Material Requirement and Supplier Mapping Boundary | **Accepted** (2026-09-09; [FG-029](../feature-gates/FG-029-bmr-supplier-workflow-v1.md) **CLOSED / OPERATIONAL FOR UAT**; ADR-008 remains **Proposed**) |

### Supplier identity / access isolation (Accepted; architecture only)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-047](ADR-047-supplier-identity-authentication-and-access-isolation.md) | Supplier Named-User Login, Membership, Sharing, and Cross-Supplier Isolation | **Accepted** (2026-09-09; architecture only; [FG-030](../feature-gates/FG-030-supplier-identity-authentication-and-access-isolation.md) **NOT IMPLEMENTATION-AUTHORIZED**) |

### Scope delivery / make-buy / procurement routing (Accepted; architecture only)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-048](ADR-048-scope-delivery-make-buy-and-procurement-routing-ownership-boundary.md) | Scope Delivery, Make-Buy, and Procurement Routing Ownership Boundary | **Accepted** (2026-09-09; [FG-031](../feature-gates/FG-031-scope-delivery-make-buy-procurement-routing-v1.md) **CLOSED / OPERATIONAL FOR UAT**) |

### QuickBooks-ready output / human-entry (Accepted; FG-032 CLOSED / OPERATIONAL FOR UAT)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-049](ADR-049-quickbooks-ready-output-ownership-and-snapshot.md) | QuickBooks-Ready Output Ownership, Snapshot, and Human-Entry Boundary | **Accepted** (2026-09-10; Joel Brayman; [FG-032](../feature-gates/FG-032-quickbooks-ready-output-entry-v1.md) **CLOSED / OPERATIONAL FOR UAT**; V1-05 **COMPLETE**; Option B POST-V1) |

### North American legal-content library ownership (Accepted; FG-024 Slice A CLOSED / OPERATIONAL FOR UAT)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-050](ADR-050-north-american-legal-content-library-ownership.md) | North American Legal Content Library Ownership and Fail-Closed Boundary | **Accepted** (2026-09-13; Joel Brayman / ChatGPT Architect; subsequent Slice A **CLOSED / OPERATIONAL FOR UAT**; subsequent Slice B and Slice C **CLOSED / OPERATIONAL FOR UAT**; TECH-A **IMPLEMENTED**; TECH-B **IMPLEMENTED**; Slice D **NOT AUTHORIZED**; live current **`f5a6b7c8d9e0 (head)`**; library **empty**) |
| [ADR-051](ADR-051-legal-content-source-and-update-lifecycle.md) | Legal Content Source Classes, Candidate-Update Lifecycle, and Slice B / Slice D Boundary | **Accepted** (2026-09-13; Joel Brayman / ChatGPT Architect; subsequent Slice B **CLOSED / OPERATIONAL FOR UAT**; subsequent Slice C **CLOSED / OPERATIONAL FOR UAT**; TECH-B **WARN** implemented for valid ACTIVE + pending candidate; Slice D **NOT AUTHORIZED**) |

### Account Recovery and transactional email (Accepted; FG-034 CLOSED / OPERATIONAL FOR UAT)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-052](ADR-052-account-recovery-and-transactional-email.md) | Web Account Recovery, Shared Transactional Email, and Supersession of ADR-041 Decision 7’s CLI-only V1 Boundary | **Accepted** (2026-09-15; Joel / ChatGPT Architect; [FG-034](../feature-gates/FG-034-account-recovery-and-transactional-email.md) **CLOSED / OPERATIONAL FOR UAT**; AUTH-D **IMPLEMENTED / PASS**; live Postmark **DEFERRED**) |

### Project work structure and closed operational / learning loop (Accepted; FG-035 OPEN / PARTIAL)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-053](ADR-053-project-work-structure-and-closed-operational-learning-loop.md) | Project Work Structure and Closed Operational / Learning Loop | **Accepted** (2026-09-15; Joel / ChatGPT Architect; [FG-035](../feature-gates/FG-035-project-work-structure-time-schedule-performance-learn.md) **OPEN / PARTIAL**; TAX/WBS / SCOPE / TIME **IMPLEMENTED**; SCH-A **IMPLEMENTED / TESTED / LIVE-MIGRATED / BOUNDED SYNTHETIC UAT PASS**; SCH-B **IMPLEMENTED / TESTED / LIVE-MIGRATED / BOUNDED SYNTHETIC UAT PASS**; later slices **NOT AUTHORIZED**) |

### Calculation result review (Accepted; not live-migrated)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-054](ADR-054-calculation-result-review-and-estimate-mapping.md) | Calculation Result Review and Estimate Mapping | **Accepted** (2026-09-26; ChatGPT Architect prompt). Migration **`j0e1f2a3b4c5` applied on the hosted validation database**. Mac primary remains **`h8c9d0e1f2a3`**. Labour mapping **DEFERRED**. |
| [ADR-055](ADR-055-project-work-package-ownership.md) | Project Work Package Ownership | **Accepted** (2026-09-26). Migration **`k1f2a3b4c5d6` in git only**. Not applied on the Mac primary. Not applied on hosted validation. |

### Field Web capture reliability (Accepted; FG-021 CLOSED)

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-043](ADR-043-field-web-capture-reliability-local-pending-and-idempotent-replay.md) | Field Web Capture Reliability, Local Pending Capture, and Idempotent Replay Architecture | **Accepted** (2026-09-02). [FG-021](../feature-gates/FG-021-field-web-v1-today-and-capture.md) **CLOSED**. SESSION-EXPIRY RECOVERY **DEFERRED / NOT YET EXERCISED**. Live current = head `d2e3f4a5b6c7`. |

CAR-001 record: [../architecture/CAR-001-calibai-product-architecture-reconciliation.md](../architecture/CAR-001-calibai-product-architecture-reconciliation.md).

Related Feature Gates: [FG-001 Proposals Module](../feature-gates/FG-001-proposals-module.md) · [FG-002 Plan Intelligence Phase A](../feature-gates/FG-002-plan-intelligence-phase-a.md) · [FG-003 Document Intelligence Readiness](../feature-gates/FG-003-document-intelligence-readiness.md).
Strategic architecture: [../architecture/](../architecture/).
M004 readiness: [../architecture/M004-plan-intelligence-readiness-report.md](../architecture/M004-plan-intelligence-readiness-report.md).
M006 readiness: [../architecture/M006-document-intelligence-readiness-report.md](../architecture/M006-document-intelligence-readiness-report.md).
M008 readiness: [../architecture/M008-sheet-intelligence-readiness-report.md](../architecture/M008-sheet-intelligence-readiness-report.md).

> ADR-017/018 are **Accepted** and implemented in [M009](../feature-gates/FG-004-m009-sheet-classification.md). ADR-026/027 are **Accepted** and implemented in [M010](../feature-gates/FG-005-m010-scale-calibration.md). ADR-028 is **Accepted** and implemented in [M011](../feature-gates/FG-007-m011-organization-foundation-and-project-commercial-context.md). ADR-029 is **Accepted** with [FG-008](../feature-gates/FG-008-labour-engine-phase-b.md) **IMPLEMENTED / VERIFIED / LIVE-MIGRATED**. [FG-009](../feature-gates/FG-009-organization-calibrated-pricing-engine.md) is **IMPLEMENTED / VERIFIED / COMMITTED / PUSHED / LIVE-MIGRATED / UAT-SMOKE-VERIFIED** (ADR-025 **Accepted**; ADR-030 **Accepted**). [FG-010](../feature-gates/FG-010-ai-takeoff-quantity-extraction-foundation.md) / M012 is **IMPLEMENTED / VERIFIED / COMMITTED / PUSHED / LIVE-MIGRATED / UAT-SMOKE-VERIFIED** (ADR-005/006/007/009/011/031 **Accepted**; ADR-010 **Proposed**; real external AI provider **not authorized**).
