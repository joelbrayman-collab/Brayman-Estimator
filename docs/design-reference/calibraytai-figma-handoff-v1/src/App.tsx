import { useEffect, useRef, useState } from 'react'
import type { ComponentProps, FormEvent, ReactNode } from 'react'
import { categories, initialEstimate, itemAmounts, money, quantityLabel, totals, units } from './estimate'
import type { Category, Estimate, EstimateItem, EstimateVersion, Unit } from './estimate'
import { actualCostEntries, approvedRevenue, costExceptions, costRows, costTotals, forecastMargin, forecastProfit, openCommitments, packageControls, variance } from './costControl'
import type { CostRow } from './costControl'

const icons = {
  home: 'M3 10 12 3l9 7M5 9v12h5v-7h4v7h5V9', layers: 'm12 3 10 5-10 5L2 8l10-5ZM2 12l10 5 10-5M2 16l10 5 10-5',
  calendar: 'M4 6h16v15H4zM4 10h16M8 3v5m8-5v5', users: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m20 0v-2a4 4 0 0 0-3-4M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Zm4-4a4 4 0 0 1 0 8',
  calculator: 'M5 3h14v18H5zM8 6h8v4H8zM8 14h1m3 0h1m3 0h1m-9 4h1m3 0h1m3 0h1', file: 'M6 3h8l4 4v14H6zM14 3v5h4M9 12h6m-6 4h6',
  cart: 'M2 3h3l3 12h11l3-8H6m3 13h.01m9 0h.01M10 20a1 1 0 1 1-2 0 1 1 0 0 1 2 0Zm9 0a1 1 0 1 1-2 0 1 1 0 0 1 2 0Z', clock: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Zm-10-5v5l3 2',
  more: 'M5 12h.01M12 12h.01M19 12h.01', left: 'm15 6-6 6 6 6', right: 'm9 6 6 6-6 6', down: 'm6 9 6 6 6-6', collapse: 'm11 6-6 6 6 6m7-12-6 6 6 6', expand: 'm6 6 6 6-6 6m7-12 6 6-6 6',
  search: 'M16 10a6 6 0 1 1-12 0 6 6 0 0 1 12 0Zm-1.5 4.5L21 21', bell: 'M18 8a6 6 0 0 0-12 0c0 7-3 8-3 9h18c0-1-3-2-3-9m-8 12a2 2 0 0 0 4 0', help: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2m0 3h.01',
  alert: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM12 7v6m0 4h.01', lock: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 5v2', edit: 'm4 16 12-12 4 4L8 20l-5 1 1-5ZM14 6l4 4',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5', print: 'M6 8V3h12v5M6 17H3V8h18v9h-3M6 14h12v7H6zM17 11h1', fullscreen: 'M9 4H4v5m11-5h5v5m0 6v5h-5m-6 0H4v-5', plus: 'M12 5v14M5 12h14', minus: 'M5 12h14',
  check: 'm5 12 4 4L19 6', close: 'm6 6 12 12M6 18 18 6', send: 'm22 2-7 20-4-9-9-4 20-7ZM22 2 11 13', panel: 'M3 4h18v16H3zM9 4v16',
}
type IconName = keyof typeof icons
function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={name === 'more' ? 3.5 : 1.7} strokeLinecap="round" strokeLinejoin="round" className="shrink-0"><path d={icons[name]} /></svg>
}

type Tone = 'primary' | 'secondary' | 'plain' | 'toolbar'
function Button({ children, icon, tone = 'secondary', label, onClick, disabled, pressed, expanded, submit }: { children?: ReactNode; icon?: IconName; tone?: Tone; label?: string; onClick?: () => void; disabled?: boolean; pressed?: boolean; expanded?: boolean; submit?: boolean }) {
  const styles = {
    primary: 'border-gold bg-gold text-action-ink hover:bg-gold-hover',
    secondary: 'border-line bg-paper text-ink hover:bg-surface',
    plain: 'border-transparent text-ink hover:bg-surface',
    toolbar: 'border-transparent text-ink hover:bg-surface-hover',
  }
  return <button type={submit ? 'submit' : 'button'} aria-label={label} aria-pressed={pressed} aria-expanded={expanded} title={label} onClick={onClick} disabled={disabled} className={`inline-flex min-h-control min-w-control items-center justify-center gap-2 rounded-control border text-sm font-semibold whitespace-nowrap disabled:cursor-not-allowed disabled:text-disabled disabled:hover:bg-transparent ${children ? 'px-2 sm:px-3' : 'px-2'} ${styles[tone]}`}>{icon && <Icon name={icon} size={16} />}{children}</button>
}

function AppBackButton({ onClick }: { onClick: () => void }) {
  return <button type="button" onClick={onClick} className="inline-flex h-5 shrink-0 items-center gap-1 rounded-control px-1.5 font-medium text-ink hover:bg-surface" aria-label="Back to previous workspace"><Icon name="left" size={13} />Back</button>
}

function WorkspaceSlot({ active, children }: { active: boolean; children: ReactNode }) {
  return <div className={active ? 'contents' : 'hidden'} aria-hidden={!active}>{children}</div>
}

const project = 'Allen Jacques'
const projectId = 'AJ-2026-001'
const estimateId = 'EST-2026-0001'
const company = 'Brayman Construction'
const proposalId = 'PROP-2026-0001'
const created = 'Dec 9, 2026'
const defaults = { title: 'Detached Garage', validUntil: '' }
type ProjectStatus = 'Active' | 'Prospective' | 'Completed'
type WorkflowStage = 'Set Up' | 'Plan' | 'Price' | 'Review' | 'Quote'
type ProjectRecord = {
  reference: string
  name: string
  customer: string
  manager: string
  workflow: WorkflowStage
  status: ProjectStatus
  start: string
  target: string
  nextAction: string
  nextDue: string
  authorizedEstimate: number
}
const registerProjects: ProjectRecord[] = [
  { reference: projectId, name: 'Detached Garage', customer: project, manager: 'Joel Brayman', workflow: 'Price', status: 'Active', start: 'Jan 12, 2027', target: 'Mar 6, 2027', nextAction: 'Freeze estimate REV1 for approval', nextDue: 'Today', authorizedEstimate: 50604.40 },
  { reference: 'BC-2026-002', name: 'Riverside Deck Replacement', customer: 'Morgan Ellis', manager: 'Ben Brayman', workflow: 'Plan', status: 'Prospective', start: 'Apr 5, 2027', target: 'May 14, 2027', nextAction: 'Confirm deck scope with customer', nextDue: 'Dec 16', authorizedEstimate: 16554.50 },
  { reference: 'BC-2026-003', name: 'Westmount Kitchen Addition', customer: 'Priya Shah', manager: 'Joel Brayman', workflow: 'Review', status: 'Active', start: 'Feb 8, 2027', target: 'Jun 18, 2027', nextAction: 'Review structural allowance', nextDue: 'Dec 13', authorizedEstimate: 148920 },
  { reference: 'BC-2026-004', name: 'Oak Street Office Fit-Out', customer: 'Northfield Dental Group', manager: 'Jordan Lee', workflow: 'Quote', status: 'Prospective', start: 'Mar 15, 2027', target: 'Jun 4, 2027', nextAction: 'Issue proposal for review', nextDue: 'Dec 18', authorizedEstimate: 96750 },
  { reference: 'BC-2026-005', name: 'Cedar Lane Exterior Renewal', customer: 'Daniel Wright', manager: 'Ben Brayman', workflow: 'Price', status: 'Active', start: 'Jan 25, 2027', target: 'Apr 9, 2027', nextAction: 'Price siding alternates', nextDue: 'Dec 14', authorizedEstimate: 68340 },
  { reference: 'BC-2025-019', name: 'Meadowbrook Workshop', customer: 'Avery Chen', manager: 'Jordan Lee', workflow: 'Quote', status: 'Completed', start: 'Aug 11, 2026', target: 'Nov 27, 2026', nextAction: 'Archive closeout documents', nextDue: 'Dec 20', authorizedEstimate: 112480 },
]
const navigation: { label: string; icon: IconName }[] = [
  { label: 'Home', icon: 'home' }, { label: 'Projects', icon: 'layers' }, { label: 'Calendar', icon: 'calendar' }, { label: 'Customers', icon: 'users' },
  { label: 'Estimator', icon: 'calculator' }, { label: 'Proposals', icon: 'file' }, { label: 'Purchasing', icon: 'cart' }, { label: 'Time & Money', icon: 'clock' },
]
const tabs = ['Proposal', 'Approvals', 'Revision History', 'Activity'] as const
type Tab = typeof tabs[number]
type Workspace = 'home' | 'projects' | 'project' | 'costs' | 'proposal' | 'estimator'
const workspaceRoutes: Record<Workspace, string> = { home: '#home', projects: '#projects', project: '#project', costs: '#costs', proposal: '#proposal', estimator: '#estimator' }
const workspaceParents: Record<Workspace, Workspace> = { home: 'home', projects: 'home', project: 'projects', costs: 'project', proposal: 'project', estimator: 'project' }
const workspaceFromLocation = (): Workspace => {
  const route = window.location.hash.replace(/^#\/?/, '').split(/[?&]/)[0].toLowerCase()
  return route === 'home' ? 'home' : route === 'projects' ? 'projects' : route === 'project' ? 'project' : route === 'costs' ? 'costs' : route === 'estimator' ? 'estimator' : 'proposal'
}
type CalibraytHistoryState = { calibraytApp: true; index: number; workspace: Workspace }
const isCalibraytHistory = (state: unknown): state is CalibraytHistoryState => Boolean(state && typeof state === 'object' && 'calibraytApp' in state && 'index' in state)
const sections = [
  { title: 'Cover', lines: [] },
  { title: 'Project Overview', lines: ['Construction of a detached residential garage for vehicle storage and general use.', 'The proposal covers site preparation, foundations, framing, roofing and exterior finishes.'] },
  { title: 'Scope of Work', lines: ['Prepare and grade the building area.', 'Install reinforced concrete foundations and slab.', 'Frame the structure and install roofing, siding and doors.'] },
  { title: 'Estimate Summary', lines: ['Site preparation - $4,800', 'Foundation and slab - $12,400', 'Framing and exterior - $24,600', 'Doors and finishes - $6,700', 'Total estimated investment - $48,500'] },
  { title: 'Project Schedule', lines: ['Preconstruction and permitting: approximately 2 weeks.', 'Site work and foundation: approximately 2 weeks.', 'Framing and finishes: approximately 4 weeks.'] },
  { title: 'Exclusions', lines: ['Utility connections, landscaping and work outside the defined building area are excluded.', 'Unforeseen site conditions will be reviewed before additional work begins.'] },
  { title: 'Terms & Conditions', lines: ['Pricing is based on the scope described in this proposal.', 'Changes to the scope require written agreement before work proceeds.'] },
  { title: 'Acceptance', lines: ['Client signature: ___________________________________', 'Date: __________________', 'Contractor signature: _______________________________'] },
]

function Logo({ compact }: { compact: boolean }) {
  return <div aria-label="CalibraytAI — Plan, Price, Build" className="relative flex h-12 items-center whitespace-nowrap">
    <svg aria-hidden="true" className="absolute -left-1 top-[4px]" width="47" height="42" viewBox="0 0 50 45" fill="none">
      <path d="M37 8A19 19 0 1 0 32 39M35 10A16 16 0 1 0 29 37" stroke="#caa05a" strokeWidth="1.4" />
      <path d="M21 1v10m0 24v9M1 23h12m19 0h12" stroke="#e0c28b" strokeWidth=".8" />
      <circle cx="21" cy="23" r="18" stroke="#ae8a52" strokeWidth=".5" strokeDasharray="1 3" />
    </svg>
    {!compact && <div className="relative ml-3.5 mt-1"><div className="text-[25px] leading-[25px] font-medium tracking-[-1.15px] text-[#fafafa]">Calibrayt<span className="text-[#d5a951]">AI</span></div><div className="mt-[3px] border-t border-[#826b45] pt-[2px] text-right text-[12px] leading-none font-medium tracking-[.08em] text-[#e8e6e0]">PLAN <span className="text-[#d4ac66]">·</span> PRICE <span className="text-[#d4ac66]">·</span> BUILD</div></div>}
  </div>
}

function Sidebar({ compact, toggle, visit, workspace }: { compact: boolean; toggle: () => void; visit: (name: string) => void; workspace: Workspace }) {
  const selected = workspace === 'home' ? 'Home' : workspace === 'estimator' ? 'Estimator' : 'Projects'
  return <aside aria-label="Main navigation" className={`flex shrink-0 flex-col bg-sidebar text-paper ${compact ? 'w-sidebar-rail' : 'w-sidebar-rail md:w-sidebar'}`}>
    <div className={`flex h-16 items-center justify-between border-b border-sidebar-line ${compact ? 'justify-center px-0' : 'px-inset'}`}>
      <div className={compact ? 'hidden' : 'hidden md:block'}><Logo compact={false} /></div>
      <button type="button" onClick={toggle} className="mx-auto grid h-control w-8 shrink-0 place-items-center rounded-control text-sidebar-icon hover:bg-sidebar-selected md:mx-0" aria-label={compact ? 'Expand sidebar' : 'Collapse sidebar'} title={compact ? 'Expand sidebar' : 'Collapse sidebar'}><Icon name={compact ? 'expand' : 'collapse'} size={16} /></button>
    </div>
    <nav className="mt-2 grid gap-0.5 px-2">
      {[...navigation, { label: 'More', icon: 'more' as const }].map(({ label, icon }) => <div key={label} className={label === 'More' ? 'mt-2 border-t border-sidebar-line pt-2' : ''}>
        <button type="button" title={label} aria-current={label === selected ? 'page' : undefined} onClick={() => visit(label)} className={`flex min-h-nav-row w-full items-center gap-3 rounded-control border-l-2 text-left text-sm font-medium ${compact ? 'justify-center px-0' : 'justify-center px-0 md:justify-start md:px-3'} ${label === selected ? 'border-gold bg-sidebar-selected' : 'border-transparent hover:bg-sidebar-selected'}`}>
          <span className="text-sidebar-icon"><Icon name={icon} /></span><span className={compact ? 'sr-only' : 'sr-only md:not-sr-only'}>{label}</span>
        </button>
      </div>)}
    </nav>
    <div className={`mt-auto border-t border-sidebar-line p-inset ${compact ? 'hidden' : 'hidden md:block'}`}><div className="flex items-center gap-2 text-sm"><span className="size-1.5 rounded-full bg-gold" /> Prototype workspace</div></div>
  </aside>
}

function Popover({ children, align = 'right' }: { children: ReactNode; align?: 'left' | 'right' }) {
  return <div className={`absolute top-full z-30 mt-2 min-w-52 rounded-md border border-line bg-paper p-1.5 text-ink shadow-sm ${align === 'left' ? 'left-0' : 'right-0'}`}>{children}</div>
}
function MenuAction({ icon, children, onClick }: { icon: IconName; children: ReactNode; onClick: () => void }) {
  return <button type="button" onClick={onClick} className="flex min-h-nav-row w-full items-center gap-2 rounded-control px-2.5 text-left text-sm hover:bg-surface"><Icon name={icon} size={16} />{children}</button>
}

function Metadata({ items, columns = 5, compact = false }: { items: { label: string; value: ReactNode }[]; columns?: 4 | 5 | 6; compact?: boolean }) {
  const grid = { 4: 'sm:grid-cols-4', 5: 'sm:grid-cols-5', 6: 'sm:grid-cols-6' }[columns]
  return <dl className={`grid shrink-0 grid-cols-2 items-center gap-y-2 border-y border-line ${compact ? 'min-h-metadata-compact py-1' : 'min-h-metadata py-1.5'} ${grid}`}>
    {items.map(({ label, value }) => <div key={label} className="min-w-0 px-3 sm:px-inset"><dt className="text-sm text-muted">{label}</dt><dd className="min-h-5 text-sm font-semibold">{value}</dd></div>)}
  </dl>
}

function Banner({ title, children, warning }: { title: string; children: ReactNode; warning: boolean }) {
  return <div role="status" className={`flex min-h-notification items-start gap-2.5 rounded-control border px-3 py-1 text-sm ${warning ? 'border-warning-line bg-warning text-warning-ink' : 'border-success-line bg-success text-success-ink'}`}><span className="mt-px"><Icon name={warning ? 'alert' : 'check'} size={17} /></span><p><strong className="font-semibold">{title}.</strong>{' '}{children}</p></div>
}

function Tabs<T extends string>({ items, namespace, label, current, onChange }: { items: readonly T[]; namespace: string; label: string; current: T; onChange: (tab: T) => void }) {
  return <div role="tablist" aria-label={label} className="flex shrink-0 gap-2 overflow-x-auto border-b border-line sm:gap-4">
    {items.map((tab, index) => <button key={tab} id={`${namespace}-tab-${index}`} type="button" role="tab" aria-selected={current === tab} aria-controls={`${namespace}-panel-${index}`} tabIndex={current === tab ? 0 : -1} onClick={() => onChange(tab)} onKeyDown={e => {
      const target = e.key === 'ArrowRight' ? (index + 1) % items.length : e.key === 'ArrowLeft' ? (index + items.length - 1) % items.length : e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : -1
      if (target >= 0) { e.preventDefault(); onChange(items[target]); document.getElementById(`${namespace}-tab-${target}`)?.focus() }
    }} className={`min-h-nav-row shrink-0 border-b-2 px-3 text-sm whitespace-nowrap focus-visible:-outline-offset-2 ${current === tab ? 'border-gold font-semibold text-gold-ink' : 'border-transparent font-medium text-muted hover:text-ink'}`}>{tab}</button>)}
  </div>
}

function PageIntro({ title, details, children }: { title: string; details: ReactNode; children: ReactNode }) {
  return <div className="mb-section-gap flex shrink-0 flex-wrap items-center justify-between gap-3">
    <div className="min-w-0"><h1 className="text-page-title font-bold tracking-[-.035em] wrap-break-word">{title}</h1><p className="flex flex-wrap items-center gap-x-2 text-muted">{details}</p></div>
    <div className="flex flex-wrap items-center gap-2">{children}</div>
  </div>
}

function Field(props: ComponentProps<'input'>) {
  return <input {...props} className={`min-h-control min-w-0 rounded-control border border-line bg-paper px-3 text-sm font-normal text-ink ${props.className ?? ''}`} />
}
function SelectField(props: ComponentProps<'select'>) {
  return <select {...props} className={`min-h-control rounded-control border border-line bg-paper px-2.5 text-sm font-normal text-ink ${props.className ?? ''}`} />
}
function NotesField(props: ComponentProps<'textarea'>) {
  return <textarea {...props} className="min-h-24 w-full resize-y rounded-control border border-line bg-paper p-3 text-sm font-normal text-ink" />
}

function DataTable({ headers, rows }: { headers: string[]; rows: ReactNode[][] }) {
  return <div className="overflow-auto rounded-md border border-line"><table className="w-full min-w-[420px] text-left text-sm"><thead className="border-b border-line bg-surface text-muted"><tr>{headers.map(header => <th scope="col" key={header} className="px-inset py-2.5 font-semibold">{header}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index} className="border-b border-line last:border-0">{row.map((cell, position) => <td key={position} className="px-inset py-3">{cell}</td>)}</tr>)}</tbody></table></div>
}

function Dialog({ title, children, close, large = false }: { title: string; children: ReactNode; close: () => void; large?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} aria-label={title} onCancel={e => { e.preventDefault(); close() }} className={`fixed inset-0 m-auto overflow-hidden rounded-lg border border-line bg-paper text-ink backdrop:bg-sidebar/60 ${large ? 'h-[94dvh] w-[96vw] max-w-none' : 'w-[min(480px,calc(100%-2rem))]'}`}>
    <div className="flex h-full flex-col"><div className="flex shrink-0 items-center justify-between gap-3 border-b border-line px-4 py-2"><h2 className="text-base font-semibold">{title}</h2><Button icon="close" label="Close dialog" tone="plain" onClick={close} /></div>{children}</div>
  </dialog>
}

type Proposal = typeof defaults
function documentLines(page: number, estimate?: Estimate) {
  if (page !== 4 || !estimate) return sections[page - 1].lines
  return [...categories.map(category => `${category} - ${money(totals(estimate, category).revenue)}`), `Total estimated investment - ${money(totals(estimate).revenue)}`]
}
function DocumentPage({ page, proposal, revision, estimate }: { page: number; proposal: Proposal; revision: number; estimate?: Estimate }) {
  return <article aria-label={`Document page ${page}: ${sections[page - 1].title}`} className="relative min-h-full bg-paper px-[9.5%] pt-[7%] pb-[12%] text-ink">
    <div className="text-center">
      <div className="text-[1.76em] leading-tight font-bold tracking-[-.035em] uppercase">{company}</div>
      <div className="mx-auto mt-[3.5%] mb-[4.3%] h-[2px] bg-gold" />
    </div>
    {page === 1 ? <div className="text-center">
      <h3 className="text-[2.01em] leading-tight font-medium tracking-[.115em] uppercase">Construction Proposal</h3>
      <p className="mt-[4.1%] text-[.94em] text-muted">Prepared for</p>
      <p className="mt-[.45%] text-[1.5em] leading-tight font-bold tracking-[-.025em]">{project}</p>
      <p className="mt-[.8%] text-[1.2em] leading-tight wrap-break-word">{proposal.title}</p>
      <dl className="mx-auto mt-[5.1%] grid max-w-[31em] grid-cols-2 gap-x-4 gap-y-2 border-y border-line py-[2%] sm:grid-cols-3">
        {[['Proposal', proposalId], ['Revision', `REV${revision}`], ['Date', created]].map(([label, value]) => <div key={label}><dt className="text-[.84em] text-muted">{label}</dt><dd className="mt-0.5 text-[.94em] font-semibold">{value}</dd></div>)}
      </dl>
      {proposal.validUntil && <p className="mt-4 text-[.9em] text-muted">Valid until {dateLabel(proposal.validUntil)}</p>}
    </div> : <div>
      <p className="mb-2 text-[.88em] font-semibold tracking-wide text-gold-ink uppercase">{proposal.title} · {proposalId}</p>
      <h3 className="mb-[4%] text-[1.85em] font-semibold tracking-tight">{sections[page - 1].title}</h3>
      <div className="grid gap-4 leading-relaxed">{documentLines(page, estimate).map(line => <p key={line}>{line}</p>)}</div>
    </div>}
    <div className="absolute right-[9.5%] bottom-[5%] left-[9.5%] flex justify-between border-t border-line pt-3 text-[.86em] text-muted"><span>{proposalId} · REV{revision}</span><span>{page} / {sections.length}</span></div>
  </article>
}

type Zoom = 'fit-page' | 'fit-width' | number
const pageWidth = 816
const pageAspect = 8.5 / 11

function Viewer({ page, zoom, setPage, setZoom, proposal, revision, estimate, download, openFullScreen }: { page: number; zoom: Zoom; setPage: (page: number) => void; setZoom: (zoom: Zoom) => void; proposal: Proposal; revision: number; estimate?: Estimate; download: () => void; openFullScreen?: () => void }) {
  const stage = useRef<HTMLDivElement>(null)
  const sheet = useRef<HTMLDivElement>(null)
  const [fittedZoom, setFittedZoom] = useState(100)
  const currentZoom = typeof zoom === 'number' ? zoom : fittedZoom
  useEffect(() => {
    const node = sheet.current
    if (!node || typeof zoom === 'number') return
    const observer = new ResizeObserver(() => setFittedZoom(Math.round(node.getBoundingClientRect().width / pageWidth * 100)))
    observer.observe(node)
    return () => observer.disconnect()
  }, [zoom])
  useEffect(() => { stage.current?.scrollTo(0, 0) }, [page, typeof zoom === 'string' ? zoom : null])
  const width = zoom === 'fit-page' ? `min(100%, ${100 * pageAspect}cqh)` : zoom === 'fit-width' ? '100%' : `${pageWidth * zoom / 100}px`
  function stepZoom(delta: number) {
    const measured = sheet.current ? Math.round(sheet.current.getBoundingClientRect().width / pageWidth * 100) : currentZoom
    setZoom(Math.max(10, measured + delta))
  }
  return <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-md border border-line">
    <div role="group" aria-label="Document controls" className="flex min-h-document-toolbar shrink-0 flex-wrap items-center justify-between gap-x-1 border-b border-line bg-surface px-1.5 text-ink lg:grid lg:grid-cols-[1fr_auto_1fr]">
      <div className="flex items-center gap-0.5 justify-self-start"><Button tone="toolbar" icon="left" label="Previous page" disabled={page === 1} onClick={() => setPage(page - 1)} /><span aria-live="polite" className="rounded-control border border-line bg-paper px-2 py-0.5 text-sm whitespace-nowrap tabular-nums"><span className="sr-only">Page </span>{page} <span className="text-muted">/ {sections.length}</span></span><Button tone="toolbar" icon="right" label="Next page" disabled={page === sections.length} onClick={() => setPage(page + 1)} /></div>
      <div className="flex items-center">
        <Button tone="toolbar" icon="minus" label="Zoom out" disabled={currentZoom <= 10} onClick={() => stepZoom(-10)} />
        <select aria-label="Document zoom" value={zoom} onChange={e => setZoom(e.target.value === 'fit-page' || e.target.value === 'fit-width' ? e.target.value : Number(e.target.value))} className="min-h-control max-w-full rounded-control bg-surface px-1 text-sm font-medium tabular-nums hover:bg-surface-hover">
          <option value="fit-page">Fit Page</option>
          <option value="fit-width">Fit Width</option>
          <option value={100}>100%</option>
          {typeof zoom === 'number' && zoom !== 100 && <option value={zoom}>{zoom}%</option>}
        </select>
        <Button tone="toolbar" icon="plus" label="Zoom in" disabled={currentZoom >= 200} onClick={() => stepZoom(Math.min(10, 200 - currentZoom))} />
      </div>
      <div className="flex items-center justify-self-end">
        <Button tone="toolbar" icon="download" label="Download PDF" onClick={download}><span className="hidden md:inline">Download</span></Button>
        <Button tone="toolbar" icon="print" label="Print proposal" onClick={() => window.print()}><span className="hidden md:inline">Print</span></Button>
        {openFullScreen && <><span aria-hidden="true" className="mx-1 h-4 w-px bg-line" /><Button tone="toolbar" icon="fullscreen" label="Full Screen" onClick={openFullScreen}><span className="hidden md:inline">Full Screen</span></Button></>}
      </div>
    </div>
    <div ref={stage} role="region" aria-label="Scrollable document page" tabIndex={0} className="min-h-0 flex-1 overflow-auto bg-surface p-2 [container-type:size] focus-visible:-outline-offset-2">
      <div ref={sheet} className="mx-auto aspect-[8.5/11] border border-line bg-paper [container-type:inline-size]" style={{ width }}>
        <div className="h-full text-[2cqw]"><DocumentPage page={page} proposal={proposal} revision={revision} estimate={estimate} /></div>
      </div>
    </div>
  </div>
}

function dateLabel(value: string) {
  return new Intl.DateTimeFormat('en-US', { year: 'numeric', month: 'short', day: 'numeric' }).format(new Date(`${value}T12:00:00`))
}

function downloadPdf(proposal: Proposal, revision: number, estimate?: Estimate) {
  const clean = (value: string) => value.normalize('NFKD').replace(/[^\x20-\x7e]/g, '').replace(/[\\()]/g, '\\$&')
  const pageIds = sections.map((_, index) => 4 + index * 2)
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', `<< /Type /Pages /Kids [${pageIds.map(id => `${id} 0 R`).join(' ')}] /Count ${sections.length} >>`, '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
  sections.forEach((section, index) => {
    const id = pageIds[index]
    const lines = index === 0 ? [project, proposal.title, `${proposalId} / REV${revision}`, created, ...(proposal.validUntil ? [`Valid until ${dateLabel(proposal.validUntil)}`] : [])] : documentLines(index + 1, estimate)
    const text = (line: string, y: number, size: number) => `BT /F1 ${size} Tf 56 ${y} Td (${clean(line)}) Tj ET\n`
    const stream = text(company.toUpperCase(), 720, 22) + '0.72 0.55 0.24 RG 56 699 m 556 699 l S\n' + text(index === 0 ? 'CONSTRUCTION PROPOSAL' : section.title, 660, 24) + lines.map((line, row) => text(line, 615 - row * 25, 12)).join('') + text(`${proposalId}  |  ${index + 1} / ${sections.length}`, 50, 10)
    objects.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ${id + 1} 0 R >>`, `<< /Length ${stream.length} >>\nstream\n${stream}endstream`)
  })
  let pdf = '%PDF-1.4\n'
  const offsets = objects.map((object, index) => { const offset = pdf.length; pdf += `${index + 1} 0 obj\n${object}\nendobj\n`; return offset })
  const start = pdf.length
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${offsets.map(offset => `${String(offset).padStart(10, '0')} 00000 n \n`).join('')}trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${start}\n%%EOF`
  const url = URL.createObjectURL(new Blob([pdf], { type: 'application/pdf' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `${proposalId}.pdf`
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 5000)
}

export default function App() {
  const [compact, setCompact] = useState(false)
  const [workspace, setWorkspace] = useState<Workspace>(workspaceFromLocation)
  const workspaceRef = useRef<Workspace>(workspaceFromLocation())
  const historyIndexRef = useRef(0)
  const allowNextPopRef = useRef(false)
  const [selectedProject, setSelectedProject] = useState<ProjectRecord>(registerProjects[0])
  const [estimate, setEstimate] = useState(initialEstimate)
  const [versions, setVersions] = useState<EstimateVersion[]>([{ number: 1, date: created, estimate: initialEstimate }])
  const [frozenEstimate, setFrozenEstimate] = useState<EstimateVersion>()
  const [tab, setTab] = useState<Tab>('Proposal')
  const [proposal, setProposal] = useState(defaults)
  const [draft, setDraft] = useState(defaults)
  const [status, setStatus] = useState<'Ready' | 'Estimate frozen' | 'Pending approval' | 'Approved'>('Ready')
  const [revision, setRevision] = useState(1)
  const [page, setPage] = useState(1)
  const [zoom, setZoom] = useState<Zoom>('fit-width')
  const [dialog, setDialog] = useState<'edit' | 'full' | 'help' | null>(null)
  const [menu, setMenu] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [notice, setNotice] = useState('')
  const [activity, setActivity] = useState([{ title: 'Proposal created', date: created }, { title: 'Estimate updated after REV1 was created', date: created }].reverse())
  const [revisions, setRevisions] = useState([{ version: 1, date: created, detail: 'Initial proposal draft' }])
  const blocked = status === 'Ready'
  const currentEstimate = versions[0]
  const estimateDirty = estimate !== currentEstimate.estimate
  const index = tabs.indexOf(tab)
  const now = () => new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date())
  const log = (title: string) => setActivity(previous => [{ title, date: now() }, ...previous])
  const toggleMenu = (name: string) => setMenu(previous => previous === name ? null : name)
  useEffect(() => {
    const route = workspaceFromLocation()
    const initialState = window.history.state
    const initialIndex = isCalibraytHistory(initialState) ? initialState.index : 0
    const replaceState: CalibraytHistoryState = { calibraytApp: true, index: initialIndex, workspace: route }
    window.history.replaceState(replaceState, '', workspaceRoutes[route])
    historyIndexRef.current = initialIndex
    workspaceRef.current = route
    setWorkspace(route)

    const applyLocation = (event?: PopStateEvent) => {
      const next = workspaceFromLocation()
      const allowedPop = allowNextPopRef.current
      if (allowedPop) allowNextPopRef.current = false
      if (next === workspaceRef.current) return
      const nextState = event?.state ?? window.history.state
      const nextIndex = isCalibraytHistory(nextState) ? nextState.index : 0
      if (!allowedPop) {
        const unsaved = (workspaceRef.current === 'estimator' && estimateDirty) || Boolean(document.querySelector('dialog[open] form'))
        if (unsaved && !window.confirm('You have unsaved changes. Leave this workspace and keep those changes available when you return?')) {
          const delta = historyIndexRef.current - nextIndex
          if (delta) {
            allowNextPopRef.current = true
            window.history.go(delta)
          } else {
            window.history.pushState({ calibraytApp: true, index: historyIndexRef.current, workspace: workspaceRef.current } satisfies CalibraytHistoryState, '', workspaceRoutes[workspaceRef.current])
          }
          return
        }
      }
      const normalizedState: CalibraytHistoryState = { calibraytApp: true, index: nextIndex, workspace: next }
      if (!isCalibraytHistory(window.history.state) || window.history.state.workspace !== next) window.history.replaceState(normalizedState, '', workspaceRoutes[next])
      historyIndexRef.current = nextIndex
      workspaceRef.current = next
      setWorkspace(next)
      setMenu(null)
      setDialog(null)
    }
    const onPopState = (event: PopStateEvent) => applyLocation(event)
    const onHashChange = () => applyLocation()
    window.addEventListener('popstate', onPopState)
    window.addEventListener('hashchange', onHashChange)
    return () => {
      window.removeEventListener('popstate', onPopState)
      window.removeEventListener('hashchange', onHashChange)
    }
  }, [estimateDirty])
  useEffect(() => { workspaceRef.current = workspace }, [workspace])
  useEffect(() => {
    const protectRefresh = (event: BeforeUnloadEvent) => {
      if (!estimateDirty && !document.querySelector('dialog[open] form')) return
      event.preventDefault()
    }
    window.addEventListener('beforeunload', protectRefresh)
    return () => window.removeEventListener('beforeunload', protectRefresh)
  }, [estimateDirty])
  useEffect(() => {
    if (!notice) return
    const timeout = setTimeout(() => setNotice(''), 4200)
    return () => clearTimeout(timeout)
  }, [notice])
  useEffect(() => {
    if (!menu) return
    const outside = (event: PointerEvent) => { if (!(event.target instanceof Element) || !event.target.closest('[data-menu]')) setMenu(null) }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setMenu(null) }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', escape) }
  }, [menu])

  function hasUnsavedChanges() {
    return (workspaceRef.current === 'estimator' && estimateDirty) || Boolean(document.querySelector('dialog[open] form'))
  }
  function navigateWorkspace(next: Workspace, confirmed = false) {
    if (workspaceRef.current === next) return true
    if (!confirmed && hasUnsavedChanges() && !window.confirm('You have unsaved changes. Leave this workspace and keep those changes available when you return?')) return false
    const currentState = window.history.state
    const currentIndex = isCalibraytHistory(currentState) ? currentState.index : historyIndexRef.current
    const nextState: CalibraytHistoryState = { calibraytApp: true, index: currentIndex + 1, workspace: next }
    window.history.pushState(nextState, '', workspaceRoutes[next])
    historyIndexRef.current = nextState.index
    workspaceRef.current = next
    setWorkspace(next)
    setMenu(null)
    setDialog(null)
    return true
  }
  function goBack() {
    if (hasUnsavedChanges() && !window.confirm('You have unsaved changes. Go back and keep those changes available when you return?')) return
    const state = window.history.state
    if (isCalibraytHistory(state) && state.index > 0) {
      allowNextPopRef.current = true
      window.history.back()
      return
    }
    const fallback = workspaceParents[workspaceRef.current]
    if (fallback !== workspaceRef.current) navigateWorkspace(fallback, true)
  }
  function visit(label: string) {
    setMenu(null)
    if (label === 'Home' || label === 'Estimator' || label === 'Projects' || label === 'Project Home' || label === 'Costs' || label === 'Proposals') {
      const next = label === 'Home' ? 'home' : label === 'Estimator' ? 'estimator' : label === 'Projects' ? 'projects' : label === 'Project Home' ? 'project' : label === 'Costs' ? 'costs' : 'proposal'
      if (next === 'proposal') { setTab('Proposal'); setPage(1) }
      navigateWorkspace(next)
      return
    }
    setNotice(`${label} is outside this workspace prototype.`)
  }
  function freeze() {
    const next = revision + 1
    setRevision(next); setStatus('Estimate frozen'); setFrozenEstimate(currentEstimate)
    setRevisions(previous => [{ version: next, date: now(), detail: `Estimate v${currentEstimate.number} frozen for approval` }, ...previous])
    log(`Estimate v${currentEstimate.number} frozen as REV${next}`)
    setNotice(`Estimate frozen. REV${next} is ready for approval.`)
  }
  function saveEstimate() {
    if (!estimateDirty) { setNotice(`Estimate v${currentEstimate.number} is up to date.`); return }
    const number = currentEstimate.number + 1
    setVersions(previous => [{ number, date: now(), estimate }, ...previous])
    setStatus('Ready')
    log(`Estimate v${number} saved; proposal requires a new freeze`)
    setNotice(`Estimate v${number} saved for this session.`)
  }
  function requestApproval() {
    setStatus('Pending approval'); setTab('Approvals')
    log(`Approval requested for REV${revision}`)
    setNotice('Approval request recorded in this prototype.')
  }
  function edit() { setDraft(proposal); setDialog('edit'); setMenu(null) }
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!draft.title.trim()) return
    if (proposal.title !== draft.title.trim() || proposal.validUntil !== draft.validUntil) {
      setProposal({ ...draft, title: draft.title.trim() }); setStatus('Ready'); log('Proposal details updated'); setNotice('Proposal updated. Freeze the estimate to continue.')
    }
    setDialog(null)
  }
  function download() { setMenu(null); downloadPdf(proposal, revision, frozenEstimate?.estimate); log('Proposal PDF downloaded'); setNotice('Proposal PDF downloaded.') }
  const viewerProps = { page, zoom, setPage, setZoom, proposal, revision, estimate: frozenEstimate?.estimate, download }
  const matches = [
    { name: 'Home', label: 'Company Home', icon: 'home' as const, search: 'company home daily agenda attention commitments projects calendar quick actions' },
    { name: 'Projects', label: 'Projects Register', icon: 'layers' as const, search: `projects register ${registerProjects.map(item => `${item.reference} ${item.name} ${item.customer}`).join(' ')}` },
    { name: 'Project Home', label: `${selectedProject.customer} — ${selectedProject.name}`, icon: 'home' as const, search: `${selectedProject.customer} ${selectedProject.name} ${selectedProject.reference} project home overview` },
    { name: 'Costs', label: `${selectedProject.name} — Cost Control`, icon: 'calculator' as const, search: `${selectedProject.customer} ${selectedProject.name} ${selectedProject.reference} costs cost control financial forecast budget actual commitments` },
    { name: 'Proposals', label: `${proposal.title} — Proposal`, icon: 'file' as const, search: `${project} ${proposal.title} ${proposalId} proposals` },
    { name: 'Estimator', label: `${proposal.title} — Estimate`, icon: 'calculator' as const, search: `${project} ${proposal.title} ${projectId} ${estimateId} estimator estimate v${currentEstimate.number}` },
  ].filter(result => result.search.toLowerCase().includes(query.trim().toLowerCase()))
  function openSearchResult(name: string) { visit(name); setQuery('') }

  return <>
    <div className="flex min-h-dvh bg-paper text-sm text-ink print:hidden md:h-dvh md:overflow-hidden">
      <Sidebar compact={compact} toggle={() => setCompact(!compact)} visit={visit} workspace={workspace} />
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-topbar shrink-0 items-center gap-2 border-b border-line px-3 sm:gap-4 sm:px-gutter">
          <div data-menu className="relative">
            <button type="button" aria-expanded={menu === 'company'} onClick={() => toggleMenu('company')} className="flex min-h-control items-center gap-2 rounded-control border border-line px-2 text-left font-semibold hover:bg-surface sm:w-[220px] sm:justify-between sm:px-3"><span className="hidden sm:inline">{company}</span><span className="sm:hidden">BC</span><Icon name="down" size={15} /></button>
            {menu === 'company' && <Popover align="left"><MenuAction icon="check" onClick={() => setMenu(null)}>{company}</MenuAction><div className="px-2.5 pb-2 text-muted">Current workspace</div></Popover>}
          </div>
          <div data-menu className="relative w-full min-w-0 max-w-[475px]">
            <div className="flex h-control items-center gap-2 rounded-control border border-line bg-surface px-2.5 text-muted focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-gold-ink"><Icon name="search" size={16} /><input aria-label="Search workspace" aria-expanded={menu === 'search'} placeholder="Search projects, customers, estimates..." className="min-w-0 flex-1 bg-transparent text-ink outline-none! placeholder:text-muted" value={query} onFocus={() => setMenu('search')} onChange={e => { setQuery(e.target.value); setMenu('search') }} onKeyDown={e => { if (e.key === 'Enter' && matches.length) openSearchResult(matches[0].name) }} /><kbd className="hidden rounded border border-line px-1.5 text-xs text-muted lg:block">Search</kbd></div>
            {menu === 'search' && <Popover align="left">{matches.length ? matches.map(result => <MenuAction key={result.name} icon={result.icon} onClick={() => openSearchResult(result.name)}>{result.label}</MenuAction>) : <p className="p-2.5 text-muted">No matching workspaces.</p>}</Popover>}
          </div>
          <div className="ml-auto flex shrink-0 items-center gap-1 sm:gap-3">
            <div data-menu className="relative"><button type="button" aria-label="Notifications" aria-expanded={menu === 'notifications'} title="Notifications" onClick={() => toggleMenu('notifications')} className="relative grid size-control place-items-center rounded-control hover:bg-surface"><Icon name="bell" size={18} /><span className="absolute top-1.5 right-1.5 size-1.5 rounded-full bg-gold" /></button>
              {menu === 'notifications' && <Popover><div className="px-2.5 py-2"><p className="font-semibold">Notifications</p><p className="mt-1 text-muted">{activity[0].title}</p></div></Popover>}</div>
            <div className="hidden sm:block"><Button tone="plain" icon="help" label="Help" onClick={() => { setMenu(null); setDialog('help') }} /></div>
            <div data-menu className="relative"><button type="button" aria-label="Jordan account" aria-expanded={menu === 'profile'} title="Jordan account" onClick={() => toggleMenu('profile')} className="grid size-control place-items-center rounded-full border border-line bg-surface font-semibold text-ink hover:bg-surface-hover">J</button>
              {menu === 'profile' && <Popover><div className="px-2.5 py-2"><p className="font-semibold">Jordan</p><p className="mt-1 text-muted">Prototype account</p></div></Popover>}</div>
          </div>
        </header>

        <main className="flex min-h-0 min-w-0 flex-1 flex-col p-inset sm:px-gutter">
          <nav aria-label="Breadcrumb" className="mb-0.5 flex min-h-5 shrink-0 flex-wrap items-center gap-1.5 text-sm text-muted">
            <AppBackButton onClick={goBack} /><span aria-hidden="true" className="h-4 w-px bg-line" />
            {workspace === 'home' ? <span aria-current="page" className="font-semibold text-ink">Company Home</span> : workspace === 'projects' ? <span aria-current="page" className="font-semibold text-ink">Projects</span> : <><button type="button" onClick={() => visit('Projects')} className="hover:text-ink hover:underline">Projects</button><Icon name="right" size={12} /><button type="button" onClick={() => visit('Project Home')} className="hover:text-ink hover:underline">{selectedProject.customer}</button><Icon name="right" size={12} /><span aria-current="page" className="font-semibold text-ink">{workspace === 'project' ? 'Project Home' : workspace === 'costs' ? 'Cost Control' : workspace === 'estimator' ? 'Estimator' : 'Proposals'}</span></>}
          </nav>
          <WorkspaceSlot active={workspace === 'home'}><CompanyHome projects={registerProjects} openProject={record => { if (navigateWorkspace('project')) setSelectedProject(record) }} visit={visit} notify={setNotice} /></WorkspaceSlot>
          <WorkspaceSlot active={workspace === 'projects'}><ProjectsRegister projects={registerProjects} openProject={record => { if (navigateWorkspace('project')) setSelectedProject(record) }} notify={setNotice} /></WorkspaceSlot>
          <WorkspaceSlot active={workspace === 'project'}><ProjectHome record={selectedProject} estimateVersion={currentEstimate.number} menu={menu} toggleMenu={toggleMenu} visit={visit} notify={setNotice} /></WorkspaceSlot>
          <WorkspaceSlot active={workspace === 'costs'}><CostControl record={selectedProject} estimateVersion={currentEstimate.number} visit={visit} notify={setNotice} canViewFinancials /></WorkspaceSlot>
          <WorkspaceSlot active={workspace === 'estimator'}><Estimator title={proposal.title} estimate={estimate} versions={versions} dirty={estimateDirty} onChange={setEstimate} onSave={saveEstimate} /></WorkspaceSlot>
          <WorkspaceSlot active={workspace === 'proposal'}>
          <PageIntro title={`${proposal.title} — Proposal`} details={<><span className="font-medium tabular-nums">{proposalId}</span><span aria-hidden="true">·</span><span className="font-semibold text-ink">Estimate v{currentEstimate.number}</span></>}>
              {blocked ? <Button tone="primary" icon="lock" disabled={estimateDirty} onClick={freeze}>Freeze Estimate</Button> : status === 'Estimate frozen' ? <Button tone="primary" icon="send" onClick={requestApproval}>Request Approval</Button> : <Button tone="secondary" icon="check" onClick={() => setTab('Approvals')}>View Approval</Button>}
              <Button icon="edit" onClick={edit}>Edit Proposal</Button>
              <div data-menu className="relative"><Button icon="more" label="Proposal actions" expanded={menu === 'actions'} onClick={() => toggleMenu('actions')} />
                {menu === 'actions' && <Popover><MenuAction icon="download" onClick={download}>Download PDF</MenuAction><MenuAction icon="clock" onClick={() => { setTab('Revision History'); setMenu(null) }}>View revisions</MenuAction></Popover>}</div>
          </PageIntro>
          <Metadata items={[
            { label: 'Status', value: <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs leading-4 ${status === 'Pending approval' ? 'bg-warning text-warning-ink' : 'bg-success text-success-ink'}`}><span className="size-1.5 rounded-full bg-current" />{status}</span> },
            { label: 'Created', value: created }, { label: 'Revision', value: `REV${revision}` }, { label: 'Valid Until', value: proposal.validUntil ? dateLabel(proposal.validUntil) : '—' }, { label: 'Issued', value: 'Not issued' },
          ]} />
          <div className="mt-section-gap mb-0.5 shrink-0">
            <Banner warning={blocked} title={blocked ? 'Approval required' : status}>
              {blocked ? `REV${revision} does not match the current estimate. ${estimateDirty ? 'Save changes in Estimator, then freeze the estimate before requesting approval.' : 'Freeze the estimate before requesting approval.'}` : status === 'Estimate frozen' ? `REV${revision} matches Estimate v${currentEstimate.number} and is ready for approval.` : status === 'Pending approval' ? `REV${revision} is awaiting review. No notifications were sent.` : `REV${revision} was approved in this prototype. The proposal has not been issued.`}
            </Banner>
          </div>
          <Tabs items={tabs} namespace="proposal" label="Proposal workspace" current={tab} onChange={setTab} />
          <section key={tab} role="tabpanel" id={`proposal-panel-${index}`} aria-labelledby={`proposal-tab-${index}`} className={`flex flex-1 flex-col ${tab === 'Proposal' ? 'mt-2 min-h-[430px] md:min-h-0' : 'min-h-0 overflow-auto'}`}>
            {tab === 'Proposal' ? <Viewer {...viewerProps} openFullScreen={() => setDialog('full')} /> : <div className="py-inset">
              <h2 className="mb-3 text-base font-bold">{tab}</h2>
              {tab === 'Approvals' && <><DataTable headers={['Revision', 'Review stage', 'Status']} rows={[[`REV${revision}`, 'Internal approval', blocked ? 'Blocked — estimate not frozen' : status === 'Estimate frozen' ? 'Not requested' : status]]} />
                {status === 'Pending approval' && <div className="mt-4 flex flex-wrap items-center gap-3"><Button tone="primary" icon="check" onClick={() => { setStatus('Approved'); log(`REV${revision} approved`); setNotice('Prototype approval recorded.') }}>Simulate Approval</Button><Button onClick={() => { setStatus('Estimate frozen'); log('Approval request withdrawn') }}>Withdraw Request</Button><p className="text-muted">This review is illustrative and does not notify anyone.</p></div>}</>}
              {tab === 'Revision History' && <DataTable headers={['Revision', 'Created', 'Change']} rows={revisions.map(item => [`REV${item.version}`, item.date, item.detail])} />}
              {tab === 'Activity' && <DataTable headers={['Activity', 'Date']} rows={activity.map(item => [item.title, item.date])} />}
            </div>}
          </section>
          </WorkspaceSlot>
        </main>
      </div>
      {notice && <div role="status" className="fixed right-4 bottom-4 z-40 max-w-[calc(100%-2rem)] rounded-md border border-line bg-sidebar px-inset py-3 text-paper">{notice}</div>}
      {dialog === 'edit' && <Dialog title="Edit Proposal" close={() => setDialog(null)}><form onSubmit={save} className="grid gap-4 p-4">
        <label className="grid gap-1.5 font-semibold">Proposal name<input required maxLength={60} value={draft.title} onChange={e => setDraft({ ...draft, title: e.target.value })} className="min-h-10 rounded border border-line px-3 font-normal" /></label>
        <label className="grid gap-1.5 font-semibold">Valid until<input type="date" value={draft.validUntil} onChange={e => setDraft({ ...draft, validUntil: e.target.value })} className="min-h-10 rounded border border-line px-3 font-normal" /></label>
        <p className="text-muted">Changing proposal details requires freezing the estimate again.</p>
        <div className="flex justify-end gap-2"><Button onClick={() => setDialog(null)}>Cancel</Button><Button tone="primary" submit>Save Changes</Button></div>
      </form></Dialog>}
      {dialog === 'full' && <Dialog title={`${proposal.title} — Proposal`} close={() => setDialog(null)} large><div className="flex min-h-0 flex-1 flex-col p-3"><Viewer {...viewerProps} /></div></Dialog>}
      {dialog === 'help' && <Dialog title={workspace === 'home' ? 'Company Home Help' : workspace === 'projects' ? 'Projects Register Help' : workspace === 'project' ? 'Project Home Help' : workspace === 'costs' ? 'Cost Control Help' : workspace === 'estimator' ? 'Estimator Workspace Help' : 'Proposal Workspace Help'} close={() => setDialog(null)}><div className="space-y-3 p-4"><p>{workspace === 'home' ? 'Company Home brings together your priority actions, the next seven days and the projects you are authorized to access.' : workspace === 'projects' ? 'Search, filter and sort the projects you are authorized to access, then select a row to open Project Home.' : workspace === 'project' ? 'Project Home brings together the current workflow, outstanding actions, upcoming commitments and links to project functions.' : workspace === 'costs' ? 'Cost Control compares the immutable approved baseline with open commitments, approved actuals and the current forecast. Financial access remains restricted.' : workspace === 'estimator' ? 'Edit line items and category markups, then save the estimate to create a version. Open Proposals to freeze the saved estimate for approval.' : 'Freeze the estimate to create a revision that can be submitted for approval. Use the Approvals tab to simulate the review.'}</p><p className="text-muted">This prototype uses sample data and resets on reload.</p><Button onClick={() => setDialog(null)}>Close</Button></div></Dialog>}
    </div>
    <div className="hidden print:block">{sections.map((section, position) => <div key={section.title} className="h-[92vh] break-after-page last:break-after-auto"><DocumentPage page={position + 1} proposal={proposal} revision={revision} estimate={frozenEstimate?.estimate} /></div>)}</div>
  </>
}

const projectFunctions = ['Overview', 'Estimate', 'Proposals', 'Purchasing', 'Schedule', 'Costs', 'Documents', 'Activity'] as const
type ProjectFunction = typeof projectFunctions[number]
const projectRegisterTabs = ['Active', 'Prospective', 'Completed', 'All Projects'] as const
type ProjectRegisterTab = typeof projectRegisterTabs[number]
type ProjectSortKey = 'reference' | 'name' | 'customer' | 'manager' | 'workflow' | 'status' | 'target' | 'nextAction'
const workflowStages: WorkflowStage[] = ['Set Up', 'Plan', 'Price', 'Review', 'Quote']
const initialActions = [
  { id: 1, title: 'Freeze estimate REV1 for approval', context: 'Proposal · REV1', due: 'Today', owner: 'Jordan' },
  { id: 2, title: 'Confirm garage door specifications', context: `Customer · ${project}`, due: 'Dec 12', owner: project },
  { id: 3, title: 'Approve concrete supplier selection', context: 'Purchasing exception', due: 'Dec 14', owner: 'Joel Brayman' },
  { id: 4, title: 'Resolve building permit exception', context: 'Required decision', due: 'Dec 15', owner: 'Jordan' },
  { id: 5, title: 'Issue approved proposal to customer', context: `Proposal · ${proposalId}`, due: 'Dec 15', owner: 'Joel Brayman' },
]
const commitments = [
  { date: 'Dec 15', dateTime: '2026-12-15', title: 'Customer proposal issue target', type: 'Customer commitment' },
  { date: 'Dec 17', dateTime: '2026-12-17', title: 'Roof truss delivery', type: 'Delivery' },
  { date: 'Dec 19', dateTime: '2026-12-19', title: 'Site layout and excavation', type: 'Scheduled work' },
  { date: 'Jan 12', dateTime: '2027-01-12', title: 'Construction start', type: 'Project milestone' },
  { date: 'Jan 26', dateTime: '2027-01-26', title: 'Foundation inspection', type: 'Inspection' },
]

function TaskToggle({ checked, label, onChange }: { checked: boolean; label: string; onChange: () => void }) {
  return <button type="button" role="checkbox" aria-checked={checked} aria-label={label} onClick={onChange} className={`grid size-5 shrink-0 place-items-center rounded-control border ${checked ? 'border-gold bg-gold text-action-ink' : 'border-line bg-paper text-muted hover:border-gold'}`}>{checked && <Icon name="check" size={14} />}</button>
}

function CompanyHome({ projects, openProject, visit, notify }: { projects: ProjectRecord[]; openProject: (project: ProjectRecord) => void; visit: (name: string) => void; notify: (notice: string) => void }) {
  const today = new Date()
  today.setHours(12, 0, 0, 0)
  const currentDate = new Intl.DateTimeFormat('en-CA', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' }).format(today)
  const agenda = [
    { offset: 0, title: 'Garage door specification call', project: projects[0], type: 'Appointment · 9:30 AM' },
    { offset: 1, title: 'Structural allowance decision point', project: projects[2], type: 'Milestone · 4:00 PM' },
    { offset: 2, title: 'Roof truss delivery', project: projects[0], type: 'Delivery · 8:00–10:00 AM' },
    { offset: 4, title: 'Foundation inspection', project: projects[0], type: 'Inspection · 1:00 PM' },
    { offset: 7, title: 'Cedar Lane site preparation', project: projects[4], type: 'Scheduled work · 7:30 AM' },
  ].map(item => {
    const date = new Date(today)
    date.setDate(today.getDate() + item.offset)
    return { ...item, date, month: new Intl.DateTimeFormat('en-CA', { month: 'short' }).format(date), day: String(date.getDate()), dateTime: date.toISOString().slice(0, 10) }
  })
  const attention = [
    { task: 'Review structural allowance', project: projects[2], owner: 'Joel Brayman', due: 'Overdue', urgency: 'overdue' },
    { task: 'Freeze estimate REV1 for approval', project: projects[0], owner: 'Joel Brayman', due: 'Today', urgency: 'urgent' },
    { task: 'Confirm siding alternates', project: projects[4], owner: 'Ben Brayman', due: 'Tomorrow', urgency: 'normal' },
    { task: 'Approve permit response', project: projects[3], owner: 'Jordan Lee', due: 'In 2 days', urgency: 'normal' },
  ]
  const myProjects = projects.filter(item => item.status !== 'Completed').slice(0, 4)
  return <>
    <section aria-labelledby="company-welcome-title" className="mb-2 grid shrink-0 overflow-hidden rounded-md border border-warning-line bg-warning/70 lg:grid-cols-[minmax(0,1fr)_28rem]">
      <div className="border-l-3 border-gold px-4 py-2.5">
        <time className="text-xs font-semibold tracking-wide text-gold-ink uppercase" dateTime={today.toISOString().slice(0, 10)}>{currentDate}</time>
        <h1 id="company-welcome-title" className="mt-0.5 text-page-title font-bold tracking-[-.035em]">Good morning, Joel.</h1>
        <p className="mt-1 max-w-3xl text-muted"><span className="font-semibold text-ink">Today’s briefing:</span> Westmount’s structural allowance is overdue, and the Detached Garage estimate is ready to freeze. Five commitments are scheduled over the next seven days.</p>
      </div>
      <div className="border-t border-warning-line bg-paper/45 p-2 lg:border-t-0 lg:border-l">
        <div className="mb-1 flex items-center justify-end gap-1">
          <Button tone="plain" icon="calendar" onClick={() => visit('Calendar')}>Company Calendar</Button>
          <Button tone="primary" icon="plus" onClick={() => notify('New Project is available as the primary company workflow but is not connected in this prototype.')}>New Project</Button>
        </div>
        <dl className="grid grid-cols-3 divide-x divide-warning-line">
          {[['Outstanding actions', attention.length], ['Overdue actions', 1], ['Upcoming commitments', agenda.length]].map(([label, value]) => <div key={label} className="px-3 py-1">
            <dd className={`text-xl leading-6 font-bold tabular-nums ${label === 'Overdue actions' ? 'text-danger' : 'text-ink'}`}>{value}</dd>
            <dt className="text-xs font-medium text-muted">{label}</dt>
          </div>)}
        </dl>
      </div>
    </section>

    <section aria-labelledby="get-to-work-title" className="mb-2 flex shrink-0 items-stretch gap-2">
      <div className="flex w-28 shrink-0 items-center"><div><h2 id="get-to-work-title" className="font-bold">Get to Work</h2><p className="text-xs text-muted">Guided workflows</p></div></div>
      {[
        { title: 'Set Up a Project', detail: 'Start with the essentials', icon: 'plus' as const, action: () => notify('Set Up a Project is available from the New Project workflow.') },
        { title: 'Price a Job', detail: 'Build a detailed estimate', icon: 'calculator' as const, action: () => visit('Estimator') },
        { title: 'Review an Estimate', detail: 'Check and prepare to quote', icon: 'check' as const, action: () => visit('Estimator') },
      ].map(action => <button key={action.title} type="button" onClick={action.action} className="group flex min-h-14 min-w-0 flex-1 items-center gap-3 rounded-md border border-line bg-paper px-3 text-left hover:border-gold hover:bg-warning/35">
        <span className="grid size-8 shrink-0 place-items-center rounded-full border border-warning-line bg-warning text-gold-ink group-hover:bg-gold group-hover:text-action-ink"><Icon name={action.icon} size={16} /></span>
        <span className="min-w-0"><span className="block font-semibold">{action.title}</span><span className="block truncate text-xs text-muted">{action.detail}</span></span>
        <span className="ml-auto text-gold-ink"><Icon name="right" size={14} /></span>
      </button>)}
    </section>

    <section aria-label="Daily company agenda" className="grid shrink-0 items-stretch gap-4 lg:grid-cols-[3fr_2fr]">
      <section aria-labelledby="company-attention-title" className="min-w-0 overflow-hidden rounded-md border border-line bg-paper">
        <div className="flex min-h-nav-row items-center justify-between gap-3 border-b border-line bg-surface px-3">
          <div><h2 id="company-attention-title" className="text-base font-bold">Your Priorities</h2><p className="text-xs text-muted">Decisions and actions that need attention</p></div>
          <span className="rounded-full bg-warning px-2 py-0.5 text-xs font-semibold text-gold-ink">{attention.length} open</span>
        </div>
        <ol>{attention.map((item, index) => <li key={item.task} className={`grid min-h-12 grid-cols-[1.5rem_minmax(0,1fr)_7.5rem_4.5rem] items-center gap-3 border-b border-line px-3 ${item.urgency === 'overdue' ? 'bg-danger-surface/45' : item.urgency === 'urgent' ? 'bg-warning/40' : ''}`}>
          <span className={`grid size-5 place-items-center rounded-full text-xs font-bold ${item.urgency === 'overdue' ? 'bg-danger text-paper' : item.urgency === 'urgent' ? 'bg-gold text-action-ink' : 'border border-line bg-paper text-muted'}`}>{index + 1}</span>
          <div className="min-w-0"><p className="font-semibold leading-5">{item.task}</p><button type="button" onClick={() => openProject(item.project)} className="text-xs text-muted hover:text-ink hover:underline">{item.project.customer} — {item.project.name}</button></div>
          <div className="min-w-0"><span className="block text-[10px] font-semibold tracking-wide text-muted uppercase">Responsible</span><span className="block truncate text-xs font-medium" title={item.owner}>{item.owner}</span></div>
          <div className="text-right"><span className="block text-[10px] font-semibold tracking-wide text-muted uppercase">Due</span><span className={`text-xs font-bold tabular-nums ${item.urgency === 'overdue' ? 'text-danger' : item.urgency === 'urgent' ? 'text-gold-ink' : 'text-ink'}`}>{item.due}</span></div>
        </li>)}</ol>
      </section>

      <section aria-labelledby="company-commitments-title" className="min-w-0 rounded-md bg-surface px-3 py-2">
        <div className="flex min-h-control items-center justify-between gap-3">
          <div><h2 id="company-commitments-title" className="text-base font-bold">Coming Up</h2><p className="text-xs text-muted">Today through the next seven days</p></div>
          <Button tone="plain" icon="calendar" onClick={() => visit('Calendar')}>View Calendar</Button>
        </div>
        <ol className="relative mt-1 before:absolute before:top-2 before:bottom-2 before:left-5 before:w-px before:bg-warning-line">{agenda.map(item => <li key={item.title} className="relative flex min-h-nav-row items-center gap-3">
          <time className="z-10 w-10 shrink-0 overflow-hidden rounded-control border border-warning-line bg-paper text-center tabular-nums" dateTime={item.dateTime}>
            <span className="block bg-warning text-[9px] leading-4 font-semibold tracking-wide text-gold-ink uppercase">{item.month}</span>
            <span className="block leading-4 font-bold">{item.day}</span>
          </time>
          <div className="min-w-0"><p className="truncate font-semibold">{item.title}</p><p className="truncate text-xs text-muted">{item.type} · {item.project.name}</p></div>
        </li>)}</ol>
      </section>
    </section>

    <section aria-labelledby="my-projects-title" className="mt-2 min-h-0 shrink overflow-hidden rounded-md border border-line bg-paper">
      <div className="flex min-h-control items-center justify-between gap-3 border-b border-line bg-surface px-3">
        <div className="flex items-center gap-2"><h2 id="my-projects-title" className="text-base font-bold">My Projects</h2><span className="text-xs text-muted">{myProjects.length} active or prospective</span></div>
        <Button tone="plain" icon="right" onClick={() => visit('Projects')}>View All Projects</Button>
      </div>
      <ul>{myProjects.map(item => <li key={item.reference}>
        <button type="button" aria-label={`Open ${item.customer} ${item.name}`} onClick={() => openProject(item)} className="grid min-h-control w-full grid-cols-[minmax(0,1.1fr)_7rem_7rem_minmax(0,1.5fr)_1.5rem] items-center gap-3 border-b border-line px-3 text-left hover:bg-surface">
          <span className="min-w-0"><span className="block truncate font-semibold">{item.name}</span><span className="block truncate text-xs text-muted">{item.customer}</span></span>
          <span className="inline-flex w-fit items-center gap-1 rounded-full border border-warning-line bg-warning px-2 py-0.5 text-xs font-semibold text-gold-ink"><span className="size-1.5 rounded-full bg-gold" />{item.workflow}</span>
          <span className={`inline-flex w-fit items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-semibold ${item.status === 'Active' ? 'bg-success text-success-ink' : 'bg-warning text-warning-ink'}`}><span className="size-1.5 rounded-full bg-current" />{item.status}</span>
          <span className="min-w-0 truncate"><span className="text-xs text-muted">Next: </span><span className="font-medium">{item.nextAction}</span></span>
          <span className="text-gold-ink"><Icon name="right" size={15} /></span>
        </button>
      </li>)}</ul>
    </section>
  </>
}

function ProjectsRegister({ projects, openProject, notify }: { projects: ProjectRecord[]; openProject: (project: ProjectRecord) => void; notify: (notice: string) => void }) {
  const [tab, setTab] = useState<ProjectRegisterTab>('Active')
  const [query, setQuery] = useState('')
  const [manager, setManager] = useState('all')
  const [stage, setStage] = useState('all')
  const [sort, setSort] = useState<{ key: ProjectSortKey; direction: 'asc' | 'desc' }>({ key: 'target', direction: 'asc' })
  const managers = [...new Set(projects.map(item => item.manager))].sort()
  const rows = projects.filter(item =>
    (tab === 'All Projects' || item.status === tab) &&
    (manager === 'all' || item.manager === manager) &&
    (stage === 'all' || item.workflow === stage) &&
    `${item.reference} ${item.name} ${item.customer} ${item.manager} ${item.nextAction}`.toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a, b) => (sort.key === 'target' ? Date.parse(a.target) - Date.parse(b.target) : a[sort.key].localeCompare(b[sort.key])) * (sort.direction === 'asc' ? 1 : -1))
  const setSortKey = (key: ProjectSortKey) => setSort(previous => ({ key, direction: previous.key === key && previous.direction === 'asc' ? 'desc' : 'asc' }))
  const sortLabel = (label: string, key: ProjectSortKey) => <Button tone="toolbar" label={`Sort by ${label}${sort.key === key ? `, currently ${sort.direction}ending` : ''}`} onClick={() => setSortKey(key)}>{label}<span aria-hidden="true" className="text-muted">{sort.key === key ? sort.direction === 'asc' ? '↑' : '↓' : ''}</span></Button>
  return <>
    <PageIntro title="Projects" details={<span>{projects.length} projects authorized for this prototype user</span>}>
      <Button tone="primary" icon="plus" onClick={() => notify('New Project is available as the primary register workflow but is not connected in this prototype.')}>New Project</Button>
    </PageIntro>
    <Tabs items={projectRegisterTabs} namespace="projects" label="Project status" current={tab} onChange={setTab} />
    <div className="flex shrink-0 flex-wrap items-center gap-2 py-2">
      <div className="relative min-w-0 grow sm:grow-0">
        <span className="pointer-events-none absolute inset-y-0 left-2.5 flex items-center text-muted"><Icon name="search" size={16} /></span>
        <Field type="search" aria-label="Search projects" placeholder="Search projects…" value={query} onChange={event => setQuery(event.target.value)} className="w-full pl-8 sm:w-72" />
      </div>
      <SelectField aria-label="Filter by project manager" value={manager} onChange={event => setManager(event.target.value)}><option value="all">All project managers</option>{managers.map(name => <option key={name}>{name}</option>)}</SelectField>
      <SelectField aria-label="Filter by workflow stage" value={stage} onChange={event => setStage(event.target.value)}><option value="all">All workflow stages</option>{workflowStages.map(name => <option key={name}>{name}</option>)}</SelectField>
      <span aria-live="polite" className="ml-auto text-muted">{rows.length} {rows.length === 1 ? 'project' : 'projects'}</span>
    </div>
    <div role="region" aria-label="Authorized projects" tabIndex={0} className="min-h-0 flex-1 overflow-auto border-y border-line focus-visible:-outline-offset-2">
      <table className="w-full min-w-5xl table-fixed text-left text-sm">
        <caption className="sr-only">Projects the current user is authorized to access</caption>
        <colgroup><col className="w-28" /><col className="w-[18%]" /><col className="w-[14%]" /><col className="w-[13%]" /><col className="w-24" /><col className="w-24" /><col className="w-32" /><col /></colgroup>
        <thead className="sticky top-0 z-10 bg-surface text-muted"><tr className="h-estimate-row">
          <th scope="col">{sortLabel('Reference', 'reference')}</th>
          <th scope="col">{sortLabel('Project', 'name')}</th>
          <th scope="col">{sortLabel('Customer', 'customer')}</th>
          <th scope="col">{sortLabel('Project manager', 'manager')}</th>
          <th scope="col">{sortLabel('Workflow', 'workflow')}</th>
          <th scope="col">{sortLabel('Status', 'status')}</th>
          <th scope="col">{sortLabel('Target complete', 'target')}</th>
          <th scope="col">{sortLabel('Next action', 'nextAction')}</th>
        </tr></thead>
        <tbody>{rows.map(item => <tr key={item.reference} role="link" tabIndex={0} aria-label={`Open ${item.customer} ${item.name}`} onClick={() => openProject(item)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); openProject(item) } }} className="h-nav-row cursor-pointer border-b border-line hover:bg-surface focus-visible:outline-2 focus-visible:-outline-offset-2">
          <td className="truncate px-3 tabular-nums text-muted">{item.reference}</td>
          <th scope="row" className="truncate px-3 text-left font-semibold" title={item.name}>{item.name}</th>
          <td className="truncate px-3" title={item.customer}>{item.customer}</td>
          <td className="truncate px-3" title={item.manager}>{item.manager}</td>
          <td className="truncate px-3">{item.workflow}</td>
          <td className="px-3"><span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-semibold ${item.status === 'Active' ? 'bg-success text-success-ink' : item.status === 'Prospective' ? 'bg-warning text-warning-ink' : 'bg-surface-hover text-muted'}`}><span className="size-1.5 rounded-full bg-current" />{item.status}</span></td>
          <td className="truncate px-3 tabular-nums">{item.target}</td>
          <td className="truncate px-3" title={`${item.nextAction} · ${item.nextDue}`}><span className="font-medium">{item.nextAction}</span><span className="text-muted"> · {item.nextDue}</span></td>
        </tr>)}</tbody>
      </table>
      {rows.length === 0 && <div className="flex items-center justify-between gap-3 p-inset"><p className="text-muted">No authorized projects match the current filters.</p><Button onClick={() => { setQuery(''); setManager('all'); setStage('all'); setTab('All Projects') }}>Clear Filters</Button></div>}
    </div>
  </>
}

function ProjectHome({ record, estimateVersion, menu, toggleMenu, visit, notify }: { record: ProjectRecord; estimateVersion: number; menu: string | null; toggleMenu: (name: string) => void; visit: (name: string) => void; notify: (notice: string) => void }) {
  const [completed, setCompleted] = useState<number[]>([])
  const currentStage = workflowStages.indexOf(record.workflow)
  const workflow = workflowStages.map((name, index) => ({ name, state: record.status === 'Completed' || index < currentStage ? 'complete' : index === currentStage ? 'current' : 'upcoming', detail: name === 'Set Up' ? 'Project details' : name === 'Plan' ? 'Scope defined' : name === 'Price' ? `Estimate v${estimateVersion}` : name === 'Review' ? 'Approval' : 'Customer issue' }))
  const openFunction = (next: ProjectFunction) => {
    if (next === 'Estimate') visit('Estimator')
    else if (next === 'Proposals') visit('Proposals')
    else if (next === 'Costs') visit('Costs')
    else if (next !== 'Overview') notify(`${next} remains accessible from Project Home but is outside this three-page prototype.`)
  }
  return <>
    <PageIntro title={`${record.customer} — ${record.name}`} details={<><span>{record.reference}</span><span aria-hidden="true">·</span><span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-semibold ${record.status === 'Active' ? 'bg-success text-success-ink' : record.status === 'Prospective' ? 'bg-warning text-warning-ink' : 'bg-surface text-muted'}`}><span className="size-1.5 rounded-full bg-current" />{record.status}</span></>}>
      <div className="hidden max-w-72 text-right lg:block"><p className="truncate font-semibold">Next: {record.nextAction}</p><p className="text-muted">Due {record.nextDue} · Review before continuing</p></div>
      <Button tone="primary" icon="lock" onClick={() => visit('Proposals')}>Review & Freeze Estimate</Button>
      <div data-menu className="relative">
        <Button icon="more" label="Project actions" expanded={menu === 'project-actions'} onClick={() => toggleMenu('project-actions')} />
        {menu === 'project-actions' && <Popover>
          <MenuAction icon="plus" onClick={() => { toggleMenu('project-actions'); notify('A new project action was added for this prototype session.') }}>Add project action</MenuAction>
          <MenuAction icon="edit" onClick={() => { toggleMenu('project-actions'); notify('Project details are illustrative in this prototype.') }}>Edit project details</MenuAction>
          <MenuAction icon="clock" onClick={() => { toggleMenu('project-actions'); notify('Recent project activity is summarized in the Activity function.') }}>View recent activity</MenuAction>
        </Popover>}
      </div>
    </PageIntro>

    <section aria-label="Project workflow" className="shrink-0 border-y border-line">
      <ol className="grid grid-cols-5">
        {workflow.map((step, index) => <li key={step.name} aria-current={step.state === 'current' ? 'step' : undefined} className={`flex min-h-nav-row min-w-0 items-center gap-2 px-2 sm:px-3 ${index > 0 ? 'border-l border-line' : ''} ${step.state === 'current' ? 'bg-warning' : ''}`}>
          <span className={`grid size-5 shrink-0 place-items-center rounded-full border text-xs font-semibold ${step.state === 'complete' ? 'border-success-line bg-success text-success-ink' : step.state === 'current' ? 'border-gold bg-gold text-action-ink' : 'border-line bg-paper text-muted'}`}>{step.state === 'complete' ? <Icon name="check" size={13} /> : index + 1}</span>
          <span className="min-w-0"><span className="block truncate font-semibold">{step.name}</span><span className="hidden truncate text-xs text-muted lg:block">{step.detail}</span></span>
        </li>)}
      </ol>
    </section>

    <Metadata columns={4} compact items={[
      { label: 'Project Manager', value: record.manager },
      { label: 'Start', value: record.start },
      { label: 'Target Complete', value: record.target },
      { label: 'Authorized Estimate', value: <span className="tabular-nums">{money(record.authorizedEstimate)} CAD</span> },
    ]} />

    <Tabs items={projectFunctions} namespace="project" label="Project functions" current="Overview" onChange={openFunction} />

    <section role="tabpanel" id="project-panel-0" aria-labelledby="project-tab-0" className="grid min-h-0 flex-1 items-start gap-6 overflow-auto pt-3 lg:grid-cols-[3fr_2fr]">
      <section aria-labelledby="outstanding-actions-title" className="min-w-0 overflow-hidden rounded-md border border-line bg-paper">
        <div className="flex min-h-nav-row items-center justify-between gap-3 border-b border-line bg-surface px-3">
          <h2 id="outstanding-actions-title" className="text-base font-bold">Outstanding Actions <span className="font-normal text-muted">({initialActions.length - completed.length})</span></h2>
          <span className="text-sm text-muted">Task · Responsible · Due</span>
        </div>
        <ul>{initialActions.map(action => {
          const done = completed.includes(action.id)
          const title = action.id === 1 ? record.nextAction : action.title
          const urgent = action.id === 1 && !done
          return <li key={action.id} className={`flex min-h-project-row items-center gap-3 border-b border-line px-3 ${done ? 'text-muted' : ''} ${urgent ? 'border-l-2 border-l-gold bg-warning/40 pl-2.5' : ''}`}>
            <TaskToggle checked={done} label={`${done ? 'Reopen' : 'Complete'} ${title}`} onChange={() => setCompleted(previous => done ? previous.filter(id => id !== action.id) : [...previous, action.id])} />
            <div className="min-w-0 flex-1"><p className={`truncate font-semibold ${done ? 'line-through' : ''}`}>{title}</p><p className="truncate text-muted">{action.context}</p></div>
            <div className="hidden w-28 shrink-0 xl:block"><span className="block text-xs text-muted">Responsible</span><span className="block truncate font-medium" title={action.id === 1 ? record.manager : action.owner}>{action.id === 1 ? record.manager : action.owner}</span></div>
            <div className="w-16 shrink-0 text-right"><span className="block text-xs text-muted">Due</span><time className={`inline-block tabular-nums ${urgent ? 'rounded-control bg-warning px-1.5 font-semibold text-gold-ink' : 'font-medium'}`}>{action.id === 1 ? record.nextDue : action.due}</time></div>
          </li>
        })}</ul>
        <div className="border-t border-line bg-paper px-1 py-0.5"><Button tone="plain" icon="right" onClick={() => notify('All outstanding project actions are shown in this prototype.')}>View all actions</Button></div>
      </section>

      <section aria-labelledby="upcoming-commitments-title" className="min-w-0 overflow-hidden rounded-md border border-line bg-paper">
        <div className="flex min-h-nav-row items-center justify-between gap-3 border-b border-line bg-surface px-3">
          <h2 id="upcoming-commitments-title" className="text-base font-bold">Upcoming Commitments</h2>
          <span className="text-sm text-muted">Chronological agenda</span>
        </div>
        <ol>{commitments.map(commitment => {
          const [month, day] = commitment.date.split(' ')
          return <li key={`${commitment.date}-${commitment.title}`} className="flex min-h-project-row items-center gap-3 border-b border-line px-3">
          <time className="w-12 shrink-0 overflow-hidden rounded-control border border-line bg-paper text-center tabular-nums" dateTime={commitment.dateTime}>
            <span className="block bg-surface py-0.5 text-[10px] font-semibold tracking-wide text-muted uppercase">{month}</span>
            <span className="block leading-5 font-bold">{day}</span>
          </time>
          <div className="min-w-0"><p className="truncate font-semibold">{commitment.title}</p><p className="truncate text-muted">{commitment.type}</p></div>
        </li>})}</ol>
        <div className="border-t border-line bg-paper px-1 py-0.5"><Button tone="plain" icon="calendar" onClick={() => visit('Calendar')}>View project calendar</Button></div>
      </section>
    </section>
  </>
}

const costTabs = ['Cost Overview', 'Baseline', 'Package Controls', 'Commitments', 'Actual Costs'] as const
type CostTab = typeof costTabs[number]

function CostSummary() {
  const values = [
    ['Revenue', approvedRevenue],
    ['Budgeted Cost', costTotals.budget],
    ['Forecast Cost', costTotals.forecast],
    ['Forecast Profit', forecastProfit],
  ] as const
  return <dl aria-label="Financial summary in CAD" className="grid min-h-metadata-compact shrink-0 grid-cols-2 items-center border-y border-line bg-surface sm:grid-cols-5">
    {values.map(([label, value]) => <div key={label} className="min-w-0 px-3"><dt className="text-xs text-muted">{label}</dt><dd className="truncate font-semibold tabular-nums">{money(value)}</dd></div>)}
    <div className="min-w-0 px-3"><dt className="text-xs text-muted">Forecast Margin</dt><dd className="font-semibold tabular-nums">{forecastMargin.toFixed(2)}%</dd></div>
  </dl>
}

function VarianceValue({ value, includeLabel = false }: { value: number; includeLabel?: boolean }) {
  const state = value > 0 ? 'favourable' : value < 0 ? 'adverse' : 'on budget'
  return <span className={`font-semibold tabular-nums ${value > 0 ? 'text-success-ink' : value < 0 ? 'text-danger' : 'text-muted'}`}>{value > 0 ? '+' : value < 0 ? '−' : ''}{money(Math.abs(value))}{includeLabel && <span className="ml-1 font-normal">· {state}</span>}</span>
}

function CostTable({ select }: { select: (row: CostRow) => void }) {
  return <div role="region" aria-label="Project cost control by category" tabIndex={0} className="shrink-0 overflow-auto border-b border-line focus-visible:-outline-offset-2">
    <table className="w-full min-w-4xl table-fixed text-left text-sm">
      <caption className="sr-only">Approved budget, open committed costs, actual costs, forecast costs and budget variance in CAD. Positive variance is favourable.</caption>
      <colgroup><col className="w-[25%]" /><col className="w-[15%]" /><col className="w-[15%]" /><col className="w-[15%]" /><col className="w-[15%]" /><col className="w-[15%]" /></colgroup>
      <thead className="bg-surface text-muted"><tr className="h-control">
        <th scope="col" className="px-3 font-semibold">Cost category</th>
        <th scope="col" className="px-3 text-right font-semibold">Approved budget</th>
        <th scope="col" className="px-3 text-right font-semibold">Open committed</th>
        <th scope="col" className="px-3 text-right font-semibold">Actual cost</th>
        <th scope="col" className="px-3 text-right font-semibold">Forecast cost</th>
        <th scope="col" className="px-3 text-right font-semibold">Budget variance</th>
      </tr></thead>
      <tbody>{costRows.map(row => <tr key={row.category} role="button" tabIndex={0} aria-label={`View ${row.category} cost detail`} onClick={() => select(row)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(row) } }} className="h-control cursor-pointer border-t border-line hover:bg-surface focus-visible:outline-2 focus-visible:-outline-offset-2">
        <th scope="row" className="px-3 text-left font-semibold">{row.category}<span className="ml-2 text-xs font-normal text-muted">View detail</span></th>
        <td className="px-3 text-right tabular-nums">{money(row.budget)}</td>
        <td className="px-3 text-right tabular-nums">{money(row.committed)}</td>
        <td className="px-3 text-right tabular-nums">{money(row.actual)}</td>
        <td className="px-3 text-right tabular-nums">{money(row.forecast)}</td>
        <td className="px-3 text-right"><VarianceValue value={variance(row)} /></td>
      </tr>)}
      <tr className="h-control border-t border-line bg-surface font-bold">
        <th scope="row" className="px-3 text-left">Total Cost</th>
        <td className="px-3 text-right tabular-nums">{money(costTotals.budget)}</td>
        <td className="px-3 text-right tabular-nums">{money(costTotals.committed)}</td>
        <td className="px-3 text-right tabular-nums">{money(costTotals.actual)}</td>
        <td className="px-3 text-right tabular-nums">{money(costTotals.forecast)}</td>
        <td className="px-3 text-right"><VarianceValue value={costTotals.budget - costTotals.forecast} /></td>
      </tr></tbody>
    </table>
  </div>
}

function CostExceptions() {
  return <section aria-labelledby="cost-exceptions-title" className="mt-2 shrink-0 overflow-hidden rounded-md border border-line bg-paper">
    <div className="flex min-h-control items-center justify-between border-b border-line bg-surface px-3">
      <h2 id="cost-exceptions-title" className="font-bold">Exceptions Requiring Attention <span className="font-normal text-muted">({costExceptions.filter(item => item.status !== 'Resolved').length})</span></h2>
      <span className="text-xs text-muted">Illustrative financial impacts · CAD</span>
    </div>
    <div className="overflow-auto"><table className="w-full min-w-5xl table-fixed text-left text-sm">
      <caption className="sr-only">Cost exceptions requiring attention</caption>
      <colgroup><col className="w-[13%]" /><col className="w-[11%]" /><col className="w-[23%]" /><col className="w-[10%]" /><col className="w-[12%]" /><col className="w-[13%]" /><col /></colgroup>
      <thead className="text-xs text-muted"><tr className="h-8"><th className="px-3 font-semibold">Item</th><th className="px-3 font-semibold">Category</th><th className="px-3 font-semibold">Reason</th><th className="px-3 text-right font-semibold">Impact</th><th className="px-3 font-semibold">Responsible</th><th className="px-3 font-semibold">Status</th><th className="px-3 font-semibold">Required action</th></tr></thead>
      <tbody>{costExceptions.map(item => <tr key={item.item} className="h-control border-t border-line">
        <th scope="row" className="truncate px-3 text-left font-semibold" title={item.item}>{item.item}</th>
        <td className="truncate px-3 text-muted">{item.category}</td>
        <td className="truncate px-3" title={item.reason}>{item.reason}</td>
        <td className={`px-3 text-right font-semibold tabular-nums ${item.impact > 0 ? 'text-danger' : 'text-success-ink'}`}>{item.impact > 0 ? '+' : '−'}{money(Math.abs(item.impact))}</td>
        <td className="truncate px-3">{item.owner}</td>
        <td className="px-3"><span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-semibold ${item.status === 'Action required' ? 'bg-danger-surface text-danger' : item.status === 'Reviewing' ? 'bg-warning text-warning-ink' : 'bg-success text-success-ink'}`}>{item.status}</span></td>
        <td className="truncate px-3" title={item.action}>{item.action}</td>
      </tr>)}</tbody>
    </table></div>
  </section>
}

function CostControl({ record, estimateVersion, visit, notify, canViewFinancials }: { record: ProjectRecord; estimateVersion: number; visit: (name: string) => void; notify: (notice: string) => void; canViewFinancials: boolean }) {
  const [tab, setTab] = useState<CostTab>('Cost Overview')
  const [selected, setSelected] = useState<CostRow>()
  const openFunction = (next: ProjectFunction) => {
    if (next === 'Overview') visit('Project Home')
    else if (next === 'Estimate') visit('Estimator')
    else if (next === 'Proposals') visit('Proposals')
    else if (next !== 'Costs') notify(`${next} remains accessible from Project Home but is outside this Cost Control reference workspace.`)
  }
  return <>
    <PageIntro title={`${record.customer} — ${record.name}`} details={<><span>{record.reference}</span><span aria-hidden="true">·</span><span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-semibold ${record.status === 'Active' ? 'bg-success text-success-ink' : record.status === 'Prospective' ? 'bg-warning text-warning-ink' : 'bg-surface text-muted'}`}><span className="size-1.5 rounded-full bg-current" />{record.status}</span></>}>
      <div className="hidden text-right lg:block"><p className="font-semibold">Authorized financial view</p><p className="text-muted">As of Dec 11, 2026 · CAD</p></div>
      <Button tone="primary" onClick={() => notify('Forecast review opened for this illustrative financial record.')}>Review Forecast</Button>
    </PageIntro>
    <Tabs items={projectFunctions} namespace="cost-project" label="Project functions" current="Costs" onChange={openFunction} />
    {!canViewFinancials ? <div className="mt-3"><Banner warning title="Restricted financial information">Owner, System Administrator or Project Economics access is required.</Banner></div> : <>
      <div className="relative">
        <Tabs items={costTabs} namespace="cost" label="Cost control functions" current={tab} onChange={setTab} />
        <span className="pointer-events-none absolute top-2.5 right-2 hidden text-xs text-muted xl:block">Variance = approved budget − forecast · Positive is favourable</span>
      </div>
      <section key={tab} role="tabpanel" id={`cost-panel-${costTabs.indexOf(tab)}`} aria-labelledby={`cost-tab-${costTabs.indexOf(tab)}`} className="flex min-h-0 flex-1 flex-col">
        {tab === 'Cost Overview' && <><CostSummary /><CostTable select={setSelected} /><CostExceptions /></>}
        {tab === 'Baseline' && <div className="mt-3 min-h-0 overflow-auto">
          <Banner warning={false} title="Approved baseline">Estimate v{estimateVersion} is the immutable approved starting point. Living commitments, actuals and forecasts do not change it.</Banner>
          <div className="mt-3"><DataTable headers={['Cost category', 'Approved cost baseline', 'Status']} rows={[...costRows.map(row => [row.category, money(row.budget), 'Locked']), ['Total Cost', money(costTotals.budget), 'Locked']]} /></div>
        </div>}
        {tab === 'Package Controls' && <div className="mt-3 min-h-0 overflow-auto">
          <p className="mb-3 text-muted">Package forecasts roll up to the living project forecast without changing the approved baseline.</p>
          <DataTable headers={['Work package', 'Approved budget', 'Forecast cost', 'Budget variance']} rows={packageControls.map(([name, budget, forecast]) => [name, money(budget), money(forecast), <VarianceValue key={name} value={budget - forecast} includeLabel />])} />
        </div>}
        {tab === 'Commitments' && <div className="mt-3 min-h-0 overflow-auto">
          <p className="mb-3 text-muted">Open committed costs exclude amounts already recorded as actual costs.</p>
          <DataTable headers={['Commitment', 'Cost category', 'Open amount', 'Status']} rows={openCommitments.map(([name, category, amount, status]) => [name, category, money(amount), status])} />
        </div>}
        {tab === 'Actual Costs' && <div className="mt-3 min-h-0 overflow-auto">
          <p className="mb-3 text-muted">Only approved invoices, receipts and labour time are included in actual costs.</p>
          <DataTable headers={['Cost item', 'Cost category', 'Actual cost', 'Source']} rows={actualCostEntries.map(([name, category, amount, source]) => [name, category, money(amount), source])} />
        </div>}
      </section>
    </>}
    {selected && <Dialog title={`${selected.category} Cost Detail`} close={() => setSelected(undefined)}>
      <div className="space-y-3 p-inset">
        <p>{selected.detail}</p>
        <dl className="grid grid-cols-2 gap-3 rounded-md border border-line bg-surface p-3">
          <div><dt className="text-muted">Approved baseline</dt><dd className="font-semibold tabular-nums">{money(selected.budget)}</dd></div>
          <div><dt className="text-muted">Open commitments</dt><dd className="font-semibold tabular-nums">{money(selected.committed)}</dd></div>
          <div><dt className="text-muted">Approved actuals</dt><dd className="font-semibold tabular-nums">{money(selected.actual)}</dd></div>
          <div><dt className="text-muted">Estimate to complete</dt><dd className="font-semibold tabular-nums">{money(selected.forecast - selected.committed - selected.actual)}</dd></div>
          <div><dt className="text-muted">Forecast cost</dt><dd className="font-semibold tabular-nums">{money(selected.forecast)}</dd></div>
          <div><dt className="text-muted">Budget variance</dt><dd><VarianceValue value={variance(selected)} includeLabel /></dd></div>
        </dl>
        <p className="text-muted">Forecast = approved actuals + open commitments + estimate to complete. Actuals are not counted twice.</p>
        <Button onClick={() => setSelected(undefined)}>Close</Button>
      </div>
    </Dialog>}
  </>
}

const estimateTabs = ['Estimate', 'Pricing & Markup', 'Summary', 'Version History'] as const
type EstimateTab = typeof estimateTabs[number]
const itemHeaders = [
  { name: '#', classes: 'text-left' },
  { name: 'Description', classes: 'text-left' },
  { name: 'Category', classes: 'text-left' },
  { name: 'Qty', classes: 'text-right' },
  { name: 'Unit', classes: 'text-left' },
  { name: 'Unit cost', classes: 'text-right' },
  { name: 'Cost', classes: 'text-right' },
  { name: 'Selling price', classes: 'text-right' },
  { name: 'Edit item', classes: 'text-center' },
]

function FinancialSummary({ estimate }: { estimate: Estimate }) {
  const { revenue, cost, profit, margin } = totals(estimate)
  return <div className="flex min-h-nav-row shrink-0 flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-line bg-surface px-inset py-2">
    <div className="font-semibold">Estimate totals <span className="font-normal text-muted">· Before tax · CAD</span></div>
    <dl className="flex flex-wrap gap-x-gutter gap-y-1 text-sm tabular-nums">
      {[['Revenue', money(revenue)], ['Cost', money(cost)], ['Profit', money(profit)], ['Margin', `${margin.toFixed(2)}%`]].map(([label, value]) => <div className="flex gap-2 whitespace-nowrap" key={label}><dt className="text-muted">{label}</dt><dd className={`font-semibold ${label === 'Revenue' ? 'text-gold-ink' : ''}`}>{value}</dd></div>)}
    </dl>
  </div>
}

function ItemEditor({ item, close, submit }: { item: EstimateItem; close: () => void; submit: (item: EstimateItem) => void }) {
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const description = String(form.get('description')).trim()
    if (!description) return
    submit({ ...item, description, category: form.get('category') as Category, unit: form.get('unit') as Unit, quantity: Number(form.get('quantity')), rate: Number(form.get('rate')), active: form.get('status') === 'active' })
  }
  return <Dialog title={item.description ? `Edit line item ${item.id}` : 'Add Estimate Item'} close={close}>
    <form onSubmit={handleSubmit} className="grid gap-3.5 p-inset">
      <label className="grid gap-1 font-semibold">Description<Field name="description" required maxLength={120} defaultValue={item.description} /></label>
      <div className="grid grid-cols-2 gap-3">
        <label className="grid gap-1 font-semibold">Category<SelectField name="category" defaultValue={item.category}>{categories.map(category => <option key={category}>{category}</option>)}</SelectField></label>
        <label className="grid gap-1 font-semibold">Unit<SelectField name="unit" defaultValue={item.unit}>{units.map(unit => <option key={unit}>{unit}</option>)}</SelectField></label>
        <label className="grid gap-1 font-semibold">Quantity<Field name="quantity" type="number" min="0.01" max="10000000" step="0.01" required defaultValue={item.quantity} /></label>
        <label className="grid gap-1 font-semibold">Unit cost (CAD)<Field name="rate" type="number" min="0" max="10000000" step="0.01" required defaultValue={item.rate} /></label>
      </div>
      <label className="grid gap-1 font-semibold">Status<SelectField name="status" defaultValue={item.active ? 'active' : 'inactive'}><option value="active">Active</option><option value="inactive">Inactive</option></SelectField></label>
      <p className="text-muted">Inactive items are excluded from estimate totals.</p>
      <div className="flex justify-end gap-2"><Button onClick={close}>Cancel</Button><Button tone="primary" submit>Apply Item</Button></div>
    </form>
  </Dialog>
}

function EstimateItems({ items, estimate, edit }: { items: EstimateItem[]; estimate: Estimate; edit: (item: EstimateItem) => void }) {
  return <table className="w-full min-w-4xl table-fixed text-left text-sm tabular-nums">
    <caption className="sr-only">Estimate line items, costs and selling prices in CAD</caption>
    <colgroup>
      <col className="w-14" />
      <col className="w-[32%]" />
      <col className="w-32" />
      <col className="w-16" />
      <col className="w-14" />
      <col className="w-24" />
      <col className="w-24" />
      <col className="w-28" />
      <col className="w-11" />
    </colgroup>
    <thead className="sticky top-0 z-10 bg-surface text-muted">
      <tr className="h-estimate-row">{itemHeaders.map((column, index) => <th key={column.name} scope="col" className={`border-b border-line px-2 font-semibold whitespace-nowrap ${column.classes}`}>{index === itemHeaders.length - 1 ? <span className="sr-only">{column.name}</span> : column.name}</th>)}</tr>
    </thead>
    <tbody>{items.map(item => {
      const amounts = itemAmounts(item, estimate)
      return <tr key={item.id} className="h-estimate-row border-b border-line hover:bg-surface">
        <td className="px-2 text-muted">{item.id}</td>
        <th scope="row" className="truncate px-2 text-left font-medium" title={item.description}>{item.description}{!item.active && <span className="ml-2 text-muted">· Inactive</span>}</th>
        <td className="truncate px-2 text-muted" title={item.category}>{item.category}</td>
        <td className="px-2 text-right">{quantityLabel(item.quantity)}</td>
        <td className="px-2 whitespace-nowrap text-muted">{item.unit}</td>
        <td className="px-2 text-right whitespace-nowrap">{money(item.rate)}</td>
        <td className="px-2 text-right whitespace-nowrap">{money(amounts.cost)}</td>
        <td className="px-2 text-right font-semibold whitespace-nowrap">{money(amounts.revenue)}</td>
        <td className="px-1"><Button tone="toolbar" icon="edit" label={`Edit line item ${item.id}`} onClick={() => edit(item)} /></td>
      </tr>
    })}</tbody>
  </table>
}

function Estimator({ title, estimate, versions, dirty, onChange, onSave }: { title: string; estimate: Estimate; versions: EstimateVersion[]; dirty: boolean; onChange: (estimate: Estimate) => void; onSave: () => void }) {
  const [tab, setTab] = useState<EstimateTab>('Estimate')
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('all')
  const [filter, setFilter] = useState('active')
  const [editing, setEditing] = useState<EstimateItem>()
  const [notesOpen, setNotesOpen] = useState(false)
  const [versionOpen, setVersionOpen] = useState<EstimateVersion>()
  const index = estimateTabs.indexOf(tab)
  const items = estimate.items.filter(item =>
    (category === 'all' || item.category === category) &&
    (filter === 'all' || item.active === (filter === 'active')) &&
    `${item.id} ${item.description}`.toLowerCase().includes(query.trim().toLowerCase()))
  function submitItem(item: EstimateItem) {
    const exists = estimate.items.some(previous => previous.id === item.id)
    onChange({ ...estimate, items: exists ? estimate.items.map(previous => previous.id === item.id ? item : previous) : [...estimate.items, item] })
    if (!exists) { setCategory('all'); setQuery(''); setFilter(item.active ? 'active' : 'inactive') }
    setEditing(undefined)
  }
  function setMarkups(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const markups = { ...estimate.markups }
    categories.forEach(name => { markups[name] = Number(data.get(name)) })
    if (categories.some(name => markups[name] !== estimate.markups[name])) onChange({ ...estimate, markups })
    setTab('Estimate')
  }
  return <>
    <PageIntro title={`${title} — Estimate`} details={<><span>{project}</span><span aria-hidden="true">·</span><span>{projectId}</span><span aria-hidden="true">·</span><span className="font-semibold text-ink">Estimate v{versions[0].number}</span><span aria-live="polite">{dirty ? '· Unsaved changes' : versions.length === 1 ? '· Draft' : '· Saved'}</span></>}>
      <Button tone="primary" onClick={onSave}>Save Estimate</Button>
    </PageIntro>
    <Tabs items={estimateTabs} namespace="estimate" label="Estimator workspace" current={tab} onChange={setTab} />
    <section key={tab} role="tabpanel" id={`estimate-panel-${index}`} aria-labelledby={`estimate-tab-${index}`} className="flex min-h-0 flex-1 flex-col">
      {tab === 'Estimate' && <>
        <div className="flex shrink-0 flex-wrap items-center gap-2 py-2">
          <div className="relative min-w-0 grow sm:grow-0">
            <span className="pointer-events-none absolute inset-y-0 left-2.5 flex items-center text-muted"><Icon name="search" size={16} /></span>
            <Field type="search" aria-label="Search estimate items" placeholder="Search items…" value={query} onChange={event => setQuery(event.target.value)} className="w-full pl-8 sm:w-64" />
          </div>
          <SelectField aria-label="Filter by category" value={category} onChange={event => setCategory(event.target.value)}><option value="all">All categories</option>{categories.map(name => <option key={name}>{name}</option>)}</SelectField>
          <SelectField aria-label="Filter by item status" value={filter} onChange={event => setFilter(event.target.value)}><option value="active">Active items</option><option value="all">All items</option><option value="inactive">Inactive items</option></SelectField>
          <Button icon="plus" onClick={() => setEditing({ id: Math.max(990, ...estimate.items.map(item => item.id)) + 10, description: '', category: category === 'all' ? 'Materials' : category as Category, quantity: 1, unit: 'ea', rate: 0, active: true })}>Add Item</Button>
          <div className="ml-auto flex items-center gap-2">
            <span aria-live="polite" className="text-muted">{items.length} {items.length === 1 ? 'item' : 'items'}</span>
            <Button icon="file" onClick={() => setNotesOpen(true)}>Estimate Notes</Button>
          </div>
        </div>
        <div role="region" aria-label="Estimate line items" tabIndex={0} className="min-h-0 flex-1 overflow-auto border-t border-line focus-visible:-outline-offset-2">
          <EstimateItems items={items} estimate={estimate} edit={setEditing} />
          {items.length === 0 && <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line p-inset"><p className="text-muted">No items match the current filters.</p><Button onClick={() => { setQuery(''); setCategory('all'); setFilter('all') }}>Clear Filters</Button></div>}
        </div>
        <FinancialSummary estimate={estimate} />
      </>}
      {tab === 'Pricing & Markup' && <div className="mt-3 min-h-0 overflow-auto">
        <p className="mb-3 text-muted">Markup is added to the direct cost of each active item in its category. Margin is profit as a share of revenue.</p>
        <form onSubmit={setMarkups}>
          <DataTable headers={['Category', 'Direct cost', 'Current selling price', 'Markup (%)']} rows={categories.map(name => [name, money(totals(estimate, name).cost), money(totals(estimate, name).revenue), <Field key={name} aria-label={`${name} markup`} className="w-24 tabular-nums" type="number" name={name} min="0" max="500" step="0.01" required defaultValue={estimate.markups[name]} />])} />
          <div className="my-3 flex justify-end"><Button submit>Apply Markup</Button></div>
        </form>
        <FinancialSummary estimate={estimate} />
      </div>}
      {tab === 'Summary' && <div className="mt-3 min-h-0 overflow-auto">
        <DataTable headers={['Category', 'Active items', 'Cost', 'Revenue', 'Profit', 'Margin']} rows={categories.map(name => {
          const total = totals(estimate, name)
          return [name, estimate.items.filter(item => item.active && item.category === name).length, money(total.cost), money(total.revenue), money(total.profit), `${total.margin.toFixed(2)}%`]
        })} />
        <div className="mt-3"><FinancialSummary estimate={estimate} /></div>
      </div>}
      {tab === 'Version History' && <div className="mt-3 min-h-0 overflow-auto">
        <p className="mb-3 text-muted">{estimateId} · Saved snapshots for this prototype session.</p>
        <DataTable headers={['Version', 'Saved', 'Revenue', 'Details']} rows={versions.map((version, position) => [`v${version.number}${position === 0 ? ' · Current' : ''}`, version.date, money(totals(version.estimate).revenue), <Button key={version.number} onClick={() => setVersionOpen(version)}>View v{version.number}</Button>])} />
      </div>}
    </section>
    {editing && <ItemEditor item={editing} close={() => setEditing(undefined)} submit={submitItem} />}
    {notesOpen && <Dialog title="Estimate Notes" close={() => setNotesOpen(false)}>
      <form className="grid gap-4 p-inset" onSubmit={event => {
        event.preventDefault()
        const notes = String(new FormData(event.currentTarget).get('notes')).trim()
        if (notes !== estimate.notes) onChange({ ...estimate, notes })
        setNotesOpen(false)
      }}>
        <label className="grid gap-1 font-semibold">Scope and assumptions<NotesField name="notes" maxLength={1500} defaultValue={estimate.notes} /></label>
        <div className="flex justify-end gap-2"><Button onClick={() => setNotesOpen(false)}>Cancel</Button><Button tone="primary" submit>Apply Notes</Button></div>
      </form>
    </Dialog>}
    {versionOpen && <Dialog title={`Estimate v${versionOpen.number}`} close={() => setVersionOpen(undefined)}>
      <div className="max-h-[75dvh] space-y-3 overflow-auto p-inset">
        <p className="text-muted">Saved {versionOpen.date} · {versionOpen.estimate.items.filter(item => item.active).length} active items</p>
        <FinancialSummary estimate={versionOpen.estimate} />
        <p className="wrap-break-word whitespace-pre-wrap">{versionOpen.estimate.notes || 'No notes for this version.'}</p>
      </div>
    </Dialog>}
  </>
}
