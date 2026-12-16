# CalibraytAI Design Standard V1

**Status:** Approved developer handoff  
**Authority:** The current prototype source and rendered pages are the authoritative visual reference.  
**Scope:** Company Home, Projects List, Project Home, Estimator, Proposal Workspace, and Cost Control.

This document records the approved system; it does not authorize visual reinterpretation. When this document and an implementation detail appear to conflict, confirm the intended behavior against the current prototype before changing it. The canonical theme tokens are in `src/index.css`, and the canonical page and component compositions are in `src/App.tsx`.

---

## 1. Master colour palette

### Core application tokens

| Semantic use | Token | Hex | Approved application |
|---|---|---:|---|
| Primary text | `ink` | `#35383C` | Headings, body text, primary labels |
| Secondary text | `muted` | `#555B62` | Metadata, captions, supporting information |
| Border/divider | `line` | `#E1DFD9` | Section borders, table rules, control outlines |
| Main workspace | `paper` | `#FFFFFF` | Page background, controls, document pages |
| Secondary surface | `surface` | `#F5F5F3` | Table headers, subtle section headers, quiet backgrounds |
| Surface hover | `surface-hover` | `#ECEBE7` | Neutral hover and selected utility states |
| Sidebar | `sidebar` | `#45494D` | Permanent application navigation |
| Sidebar selected | `sidebar-selected` | `#575B5F` | Selected and hovered sidebar rows |
| Sidebar icon | `sidebar-icon` | `#DADDE0` | Navigation icons |
| Sidebar divider | `sidebar-line` | `#686C70` | Sidebar rules and boundaries |
| Primary gold | `gold` | `#C49A42` | Primary actions, active rules, restrained highlights |
| Gold hover | `gold-hover` | `#D0AA58` | Primary button hover |
| Gold text | `gold-ink` | `#78561C` | Text on warm light surfaces and active tabs |
| Action text | `action-ink` | `#2B2D30` | Text/icons on gold controls |
| Disabled | `disabled` | `#74777A` | Disabled control text |

### Warm, success, warning, and danger states

| State | Surface | Border | Text |
|---|---:|---:|---:|
| Warm ivory / warning | `#FBF5E8` | `#ECDBB4` | `#674712` |
| Success / favourable | `#F1F5ED` | `#DCE4D5` | `#35482C` |
| Danger / overdue / adverse | `#FBEDED` | `#EBCACA` | `#B33A3A` |

Warm ivory is a selective emphasis surface, not a default page background. It is approved for the Company Home briefing, current workflow cues, warnings, and restrained gold-adjacent highlights. Danger colour is reserved for overdue, blocked, destructive, or adverse states. Success colour is reserved for active, complete, approved, or favourable states.

### Brand artwork

The CalibraytAI logo is an inline SVG and styled wordmark in `Logo`. Its internal gold and light artwork values are part of the logo asset, not general-purpose interface tokens. Do not recolour, redraw, or substitute the approved logo.

### Colour usage rules

- Use white as the primary workspace and document surface.
- Use graphite only for the application sidebar and transient dark notifications; do not introduce dark content panels.
- Use gold selectively. One primary action should lead each workspace.
- Use borders and surface changes before adding shadows. Content panels do not use heavy elevation or gradients.
- Popovers may use the existing small shadow; ordinary sections remain flat.
- Financial information uses semantic favourable/adverse colour only where authorization and context permit.

---

## 2. Typography and hierarchy

### Font family

```css
Inter, "Segoe UI", system-ui, sans-serif
```

Inter is preferred. Segoe UI and the system sans-serif stack provide approved fallbacks. Font smoothing is enabled at the document level.

### Type scale

| Role | Size / line height | Weight | Notes |
|---|---|---:|---|
| Page title / primary greeting | `24px / 30px` | 700 | Tight `-0.035em` tracking |
| Section title | `16px` | 700 | Compact operational headings |
| Body / controls / tables | `14px / 20px` | 400–600 | Default application scale |
| Supporting labels | `12px` | 500–600 | Captions, table context, metadata |
| Micro label | `9–10px` | 600 | Calendar month and compact uppercase labels only |
| Brand wordmark | `25px` | 500 | Fixed inside `Logo`; not a content style |

### Weight and hierarchy rules

- `700`: page titles, key totals, section headings, and strong numerical indicators.
- `600`: buttons, table row titles, active tabs, status text, and important metadata.
- `500`: secondary interactive labels and quiet emphasis.
- `400`: normal body copy and descriptive information.
- Uppercase with restrained tracking is limited to micro-labels, date blocks, and document labels.
- Tabular numerals are used for currency, dates, quantities, percentages, and indicator counts.
- Avoid oversized display type. The approved maximum application title is 24px.

---

## 3. Application shell and navigation dimensions

| Element | Approved dimension |
|---|---:|
| Expanded sidebar | `210px` |
| Compact sidebar rail | `60px` |
| Sidebar brand row | `64px` |
| Top navigation bar | `48px` |
| Sidebar/navigation row | `40px` |
| Standard control | `36px` minimum height |
| Document toolbar | `38px` minimum height |
| Estimator row | `38px` |
| Project action row | `52px` where the richer two-line treatment is used |
| Standard corner radius | `5px` |

### Sidebar

- Background: soft graphite `#45494D`.
- Expanded width at the approved desktop targets: 210px.
- Selected row: `#575B5F`, with a 2px gold left rule.
- Icons use the approved line icon set and `sidebar-icon`.
- Navigation order: Home, Projects, Calendar, Customers, Estimator, Proposals, Purchasing, Time & Money, then More after a divider.
- The logo remains at the top; the prototype-workspace label remains at the bottom.
- The collapse control changes the sidebar to a 60px icon rail.

### Top navigation

- Fixed 48px height with a bottom border.
- Company selector at left; 220px on larger screens.
- Global search grows to a maximum width of 475px.
- Notifications, Help, and profile controls align right.
- Controls use the 36px control height and neutral surfaces.

---

## 4. Page spacing, alignment, and composition

### Canonical spacing tokens

| Token/use | Value |
|---|---:|
| Main horizontal gutter | `20px` |
| Main inset / compact page padding | `16px` |
| Section gap | `10px` |
| Standard metadata height | `55px` |
| Compact metadata height | `48px` |
| Notification minimum height | `32px` |

### Layout rules

- The main content region uses 16px vertical padding and 20px horizontal padding at `sm` and above.
- Breadcrumbs sit inside the page flow and do not create a separate toolbar.
- Titles, metadata, tabs, and toolbars are compact and vertically aligned to the standard control and navigation dimensions.
- Prefer one-pixel dividers and subtle background changes to nested cards.
- Use a maximum of one dominant primary action per workspace.
- Use the approved 60/40 split (`3fr 2fr`) for Company Home operations and Project Home overview content.
- Long data regions scroll locally. The desktop application shell remains fixed to the viewport.
- Keep primary information above the fold; avoid decorative whitespace and repeated descriptions.

---

## 5. Controls and data presentation

### Buttons

All standard buttons use:

- Minimum height: 32px on desktop, 44px on touch and phone (Button Refinement Directive, 16 Dec 2026; supersedes 36px for buttons).
- Radius: 5px.
- 13px semibold text.
- Text only: no icons, gradients or drop shadows on buttons.
- Hierarchy follows the purpose of the action, never its position: Primary (muted gold) for the principal action, Secondary (neutral border, graphite text), Plain (Back, Cancel), compact text row actions inside tables, burgundy Destructive. Implemented in `design-system/buttons.css`.
- Horizontal padding: 12px where a label is present.
- Visible keyboard focus using a 2px current-colour outline with a 2px offset.

| Variant | Treatment |
|---|---|
| Primary | Gold border/background, dark action text, gold-hover background |
| Secondary | White background, standard border, ink text, surface hover |
| Plain | Transparent border, ink text, surface hover |
| Toolbar | Transparent border, compact spacing, surface-hover background |

Disabled controls retain layout, use `disabled`, and do not gain a hover fill.

### Universal Back button

- Appears first in the breadcrumb row on every workspace.
- Uses a left arrow plus the text **Back**.
- Compact 20px height; neutral text and surface hover.
- Followed by a 16px vertical divider before the breadcrumb.
- It does not receive a separate row or add page height.

Behavior is documented in [Navigation behavior](#10-route-structure-and-navigation-relationships).

### Tabs

- 40px minimum height.
- Bottom border across the tab group.
- Active tab: 2px gold bottom rule, semibold `gold-ink` text.
- Inactive tab: medium muted text; hover changes to primary ink.
- Tabs scroll horizontally when the available width is insufficient.
- Arrow Left/Right, Home, and End keyboard navigation is supported.

### Tables and list registers

- Header background: `surface`.
- Header labels: muted and semibold.
- Row separators: one-pixel `line`.
- Row hover: `surface`.
- Numeric columns are right-aligned and use tabular numerals.
- Register rows are keyboard reachable and open with Enter or Space.
- Compact control tables use 36px rows; Estimator uses 38px rows; Projects Register uses 40px rows.
- Rich project action rows may use 52px when two lines and controls are needed.
- Sticky headers are approved for long, locally scrolling registers.
- Minimum table widths may create local table scrolling below desktop target sizes; they must not create document-level horizontal overflow.

### Forms

- Inputs and selects use a minimum 36px height.
- White background, `line` border, 5px radius, and 14px normal-weight text.
- Standard horizontal input padding: 12px.
- Select horizontal padding: 10px.
- Notes fields have a 96px minimum height and may resize vertically.
- Labels are semibold; supporting or validation copy uses muted text.

### Notifications, banners, and dialogs

- Inline banners use a 32px minimum height, 5px radius, one-pixel semantic border, and 14px text.
- Warning banners use warm ivory; success banners use the success palette.
- Transient notices appear at bottom-right on graphite with white text.
- Dialogs use a white surface, line border, restrained 8px radius, and graphite backdrop at 60% opacity.
- Standard dialogs are no wider than 480px (with viewport insets); full-screen document dialogs use 96vw × 94dvh.
- Popovers use a white surface, standard border, 6px padding, and the only approved small utility shadow.

### Status indicators

- Status pills are compact, rounded, and semibold with a small current-colour dot where appropriate.
- **Active / complete / approved / favourable:** success palette.
- **Prospective / current / attention / pending:** warm warning palette.
- **Completed / neutral / unavailable:** neutral surface and muted text.
- **Overdue / adverse / blocked:** danger palette.
- Do not communicate status by colour alone; retain the visible status label.

---

## 6. Reusable components

The current prototype defines the reusable visual primitives in `src/App.tsx`.

| Component | Purpose and approved styling |
|---|---|
| `Logo` | Approved CalibraytAI inline brand artwork and wordmark |
| `Icon` | Shared 24×24-viewBox line icon system; normal stroke 1.7 |
| `Sidebar` | Expanded/compact graphite application navigation |
| `Button` | Primary, secondary, plain, and toolbar control variants |
| `AppBackButton` | Universal history-aware Back control |
| `WorkspaceSlot` | Keeps workspace state mounted while hiding inactive routes |
| `Popover` / `MenuAction` | Compact application menus |
| `PageIntro` | Standard title, details, and action alignment |
| `Metadata` | Four-, five-, or six-column compact definition list |
| `Banner` | Semantic warning and success notification |
| `Tabs` | Accessible tab group with keyboard navigation |
| `Field` / `SelectField` / `NotesField` | Standard form controls |
| `DataTable` | General bordered data table with local overflow |
| `Dialog` | Standard and large modal shell |
| `Viewer` / `DocumentPage` | Proposal document controls and paginated preview |
| `TaskToggle` | Compact completion checkbox used in operational lists |

Page-level components—`CompanyHome`, `ProjectsRegister`, `ProjectHome`, `Estimator`, and `CostControl`—compose these primitives. Reuse these patterns before adding a new abstraction.

---

## 7. Responsive desktop standards

### Approved target: 1366 × 768

- Expanded sidebar: 210px.
- Application area after sidebar: 1156px.
- Main content width after 20px side gutters: approximately 1116px.
- Workspace height below the 48px top bar: 720px.
- Primary daily information must remain visible above the fold.
- Company Home and Project Home use the 60/40 split at this width.
- Dense registers use local scrolling rather than increasing page height.

### Approved target: 1440 × 900

- Expanded sidebar: 210px.
- Application area after sidebar: 1230px.
- Main content width after side gutters: approximately 1190px.
- Workspace height below the top bar: 852px.
- The additional height may show more local table content; spacing and component sizes do not expand.

### Breakpoint behavior

- Tailwind defaults apply: `sm` 640px, `md` 768px, `lg` 1024px, `xl` 1280px.
- The desktop shell is viewport-height and suppresses document-level overflow from workspaces.
- Below `md`, the sidebar becomes the 60px rail unless explicitly expanded.
- At `lg`, approved 60/40 page grids become two columns; below `lg`, they stack.
- Metadata starts as two columns and expands to its configured count from `sm`.
- Low-priority supporting labels may hide at smaller breakpoints.
- Toolbar labels may hide while icons and accessible labels remain.
- Tables and tab rows may scroll inside their own regions.
- The page must not introduce horizontal document overflow at either approved target.

---

## 8. Approved reference pages

### Company Home — `/#home`

- Warm ivory daily briefing with personalized greeting, current date, and concise project-derived summary.
- Three indicators: outstanding actions, overdue actions, and upcoming commitments.
- Compact **Get to Work** shortcuts for Set Up a Project, Price a Job, and Review an Estimate.
- 60/40 operational split:
  - **Your Priorities:** overdue first, full task description, project, responsible person, and due state.
  - **Coming Up:** chronological seven-day timeline with calendar date blocks and calendar access.
- Compact **My Projects** overview with customer, workflow, status, next action, and direct Project Home access.
- No analytics charts, KPI card grid, financial disclosure, or oversized welcome treatment.

### Projects List — `/#projects`

- Status tabs: Active, Prospective, Completed, All Projects.
- Search plus manager and workflow filters.
- Sortable, keyboard-accessible compact register.
- Sticky header and 40px rows.
- New Project is the single primary action.
- Selecting a project opens Project Home and preserves register state for Back navigation.

### Project Home — `/#project`

- Customer/project title, reference, status, next action, and one primary workflow action.
- Five-step Set Up → Plan → Price → Review → Quote progression.
- Compact project metadata.
- Project-function tabs: Overview, Estimate, Proposals, Purchasing, Schedule, Costs, Documents, Activity.
- Approved 60/40 layout for outstanding actions and upcoming commitments.

### Estimator — `/#estimator`

- Compact CAD estimating table with fixed header and 38px rows.
- Search/filter, Add Item, category markup, versions, and notes.
- Financial summary remains anchored at the bottom of the workspace.
- Currency uses CAD formatting and tabular numerals.
- Unsaved changes are protected during internal navigation and refresh.

### Proposal Workspace — `/#proposal`

- Proposal, Approvals, Revision History, and Activity tabs.
- Exact revision/estimate mismatch warning remains authoritative.
- Document viewer defaults to Fit Width and supports Fit Page, manual zoom, page navigation, download, print, and full-screen view.
- Approval workflow remains visibly illustrative; do not imply external notifications or a connected approval service.

### Cost Control — `/#costs`

- Project-function navigation with Costs selected.
- Secondary tabs: Cost Overview, Baseline, Package Controls, Commitments, Actual Costs.
- Approved summary, category table, and exception treatment.
- Positive variance is favourable; negative variance is adverse.
- The approved baseline is immutable; living commitments, actuals, and forecast remain distinct.
- Financial content is permission-aware and does not appear on Company Home.

---

## 9. Interaction and accessibility standards

- Use semantic buttons, tables, headings, landmarks, tabs, dialogs, and status regions.
- Interactive table rows support click, Enter, and Space.
- Icon-only controls require an accessible label and tooltip/title.
- Focus-visible controls use the global 2px outline.
- Dialog Escape handling is explicit and returns control through the component close action.
- Status information always includes text.
- Reduced-motion preferences reduce animation and transition durations to effectively immediate.
- Do not remove visible labels to create a more minimal appearance.

---

## 10. Route structure and navigation relationships

### Hash routes

| Workspace | Canonical hash |
|---|---|
| Company Home | `#home` |
| Projects List | `#projects` |
| Project Home | `#project` |
| Cost Control | `#costs` |
| Proposal Workspace | `#proposal` |
| Estimator | `#estimator` |

The parser accepts both `#route` and `#/route` forms and normalizes case. An unknown or empty route currently falls back to Proposal Workspace; consumers should use the canonical hashes above.

### Navigation model

- Internal navigation uses `history.pushState`, not external navigation.
- Each history entry stores an application marker, workspace, and internal index.
- Initial and manually edited hashes are normalized with `replaceState`.
- `popstate` and `hashchange` keep rendered workspace state synchronized with the URL.
- Workspaces remain mounted inside `WorkspaceSlot`; filters, selected tabs, drafts, and local scroll state remain available when returning through history.
- Browser Back and Forward traverse internal workspace entries.
- The universal Back button uses browser history when an earlier internal entry exists.
- When no earlier internal entry exists, the logical fallback is:
  - Projects List → Company Home
  - Project Home → Projects List
  - Cost Control → Project Home
  - Estimator → Project Home
  - Proposal Workspace → Project Home
  - Company Home → remains Company Home
- Back never intentionally sends the user outside the application.
- Estimator or open-form changes trigger a confirmation before leaving. Refresh protection is enabled while those changes exist.

### Primary route relationships

```text
Company Home
├── Projects List
│   └── Project Home
│       ├── Estimator
│       ├── Proposal Workspace
│       └── Cost Control
├── Estimator (guided shortcut)
└── Calendar (prototype notice; no standalone reference page)
```

Sidebar destinations without a reference workspace remain visible as approved shell navigation and currently show a prototype notice. They must not be replaced with fabricated pages during implementation.

---

## 11. Source-of-truth files

| File | Responsibility |
|---|---|
| `src/index.css` | Tailwind import, semantic design tokens, focus and reduced-motion rules |
| `src/App.tsx` | Application shell, logo/icons, shared components, routes, and all approved reference pages |
| `src/estimate.ts` | Estimator sample model, formatting, and calculations |
| `src/costControl.ts` | Cost Control sample data and calculations |
| `src/main.tsx` | React entry point and global stylesheet import |
| `index.html` | Vite application shell |
| `vite.config.ts` | Vite, React, Tailwind, alias, and Make integration |
| `package.json` / `pnpm-lock.yaml` | Runtime and build dependency contract |
| `CALIBRAYTAI_DESIGN_STANDARD_V1.md` | Approved developer handoff |

All interface artwork currently used by the application—including the CalibraytAI logo and shared icons—is embedded in source as SVG paths. There is no separate runtime image-asset dependency for the approved pages.

---

## 12. Build and export readiness

### Local build

Use the project-pinned package manager:

```bash
pnpm install
pnpm exec tsc --noEmit
pnpm build
```

The production output is written to `dist/`. Source development uses the existing Vite entry points.

### Export the complete prototype

For a developer handoff, export the project root so the archive includes source, embedded assets, configuration, lockfile, and this standard. Exclude generated dependencies and version-control internals:

```bash
zip -r calibraytai-prototype-v1.zip . \
  -x "node_modules/*" ".git/*" "dist/*"
```

The recipient can run `pnpm install` and `pnpm build` to reproduce the production bundle. If a directly deployable static bundle is also required, run `pnpm build` first and either:

1. include `dist/` in a second deployment archive, or
2. remove `"dist/*"` from the export exclusion and include it alongside the authoritative source.

The source archive should always include this Markdown file. The production `dist/` directory is derived output and does not replace the source or design standard.

---

## Change control

The CalibraytAI visual design represented here is approved. Future work should:

1. reuse the semantic tokens and shared components,
2. preserve the shell and approved page compositions,
3. treat visual changes as explicit design-system revisions, and
4. update this document and its version only after approval.
