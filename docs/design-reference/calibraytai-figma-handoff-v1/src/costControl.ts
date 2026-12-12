export type CostCategory = 'Materials' | 'Labour' | 'Subcontractors' | 'Equipment' | 'Other costs'

export type CostRow = {
  category: CostCategory
  budget: number
  committed: number
  actual: number
  forecast: number
  detail: string
}

export const approvedRevenue = 50604.40

export const costRows: CostRow[] = [
  { category: 'Materials', budget: 19850, committed: 6200, actual: 7100, forecast: 20570, detail: 'Framing package, concrete, roofing and exterior materials.' },
  { category: 'Labour', budget: 12960, committed: 0, actual: 4320, forecast: 13280, detail: 'Approved labour time at the estimate labour rate.' },
  { category: 'Subcontractors', budget: 7400, committed: 5900, actual: 0, forecast: 7400, detail: 'Garage door and electrical subcontract packages.' },
  { category: 'Equipment', budget: 2455, committed: 850, actual: 920, forecast: 2355, detail: 'Excavation, compaction and lifting equipment.' },
  { category: 'Other costs', budget: 950, committed: 0, actual: 280, forecast: 930, detail: 'Permit, inspection and miscellaneous direct costs.' },
]

export const costTotals = costRows.reduce((sum, row) => ({
  budget: sum.budget + row.budget,
  committed: sum.committed + row.committed,
  actual: sum.actual + row.actual,
  forecast: sum.forecast + row.forecast,
}), { budget: 0, committed: 0, actual: 0, forecast: 0 })

export const forecastProfit = approvedRevenue - costTotals.forecast
export const forecastMargin = forecastProfit / approvedRevenue * 100
export const variance = (row: Pick<CostRow, 'budget' | 'forecast'>) => row.budget - row.forecast

export const costExceptions = [
  { item: 'Framing lumber', category: 'Materials', reason: 'Supplier quote exceeds the approved baseline allowance.', impact: 720, owner: 'Joel Brayman', status: 'Action required', action: 'Approve alternate supplier or change order.' },
  { item: 'Framing labour', category: 'Labour', reason: 'Eight additional hours forecast after site-layout change.', impact: 320, owner: 'Jordan', status: 'Reviewing', action: 'Confirm revised labour plan.' },
  { item: 'Compactor rental', category: 'Equipment', reason: 'Equipment returned one day earlier than planned.', impact: -100, owner: 'Ben Brayman', status: 'Resolved', action: 'Close remaining rental commitment.' },
] as const

export const openCommitments = [
  ['Lumber supply order', 'Materials', 6200, 'Open'],
  ['Garage door subcontract', 'Subcontractors', 3500, 'Approved'],
  ['Electrical subcontract', 'Subcontractors', 2400, 'Approved'],
  ['Compaction equipment rental', 'Equipment', 850, 'Open'],
] as const

export const actualCostEntries = [
  ['Ready-mix concrete', 'Materials', 3900, 'Approved invoice'],
  ['Framing package deposit', 'Materials', 3200, 'Approved invoice'],
  ['Framing labour', 'Labour', 4320, 'Approved time'],
  ['Site equipment', 'Equipment', 920, 'Approved invoice'],
  ['Permit fees', 'Other costs', 280, 'Approved receipt'],
] as const

export const packageControls = [
  ['Sitework', 5800, 5600],
  ['Foundation', 10900, 11520],
  ['Structure & envelope', 18100, 18500],
  ['Doors & services', 7865, 7915],
  ['Contingency', 950, 1000],
] as const
