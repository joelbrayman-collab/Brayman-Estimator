# Design reference (permanent, authoritative)

`calibraytai-figma-handoff-v1/` is the approved CalibraytAI Figma design handoff (Design Handoff V1, received 12 Dec 2026).
It is the permanent visual reference for Claude and Cursor. Where the running app and this reference differ, the
reference governs the visual result; business logic, permissions, data and approved branding are never changed to match it.

Contents
- `CALIBRAYTAI_DESIGN_STANDARD_V1.md` — Master Design Standard V1 (also copied one level up).
- `src/` — the prototype source (React + Tailwind). `App.tsx` holds the six reference pages: Company Home (`CompanyHome`),
  Projects register (`ProjectsRegister`), Project Home (`ProjectHome`), Estimator, Proposals, Cost Control.
- `reference-screenshots/` — rendered from this source at 1366x768, 1440x900 and 1024x768: `1_company_home`,
  `2_projects_register`, `3_project_home`, `4_estimator`, `5_proposals`, `6_cost_control`.
  The package contained no screenshots; these were generated from the prototype source (sample data).
- `package.json`, `pnpm-lock.yaml`, `vite.config.ts`, `tsconfig.json`, `index.html`, `public/` — enough to rebuild the prototype.

Excluded on purpose: `node_modules`, build output (`dist`), the Figma Make deployment scripts (`.figma/`), and the
prototype's own agent instruction files (`AGENTS.md`, `CLAUDE.md`), which are not instructions for this repository.

Rebuild the prototype: `cd docs/design-reference/calibraytai-figma-handoff-v1 && npm install --legacy-peer-deps && npx vite build`
(the prototype is reference only; it is not part of the application and is not deployed).
