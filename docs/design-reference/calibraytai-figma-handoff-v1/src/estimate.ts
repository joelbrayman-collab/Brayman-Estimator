export const categories = ['Materials', 'Labour', 'Equipment', 'Subcontractors'] as const
export type Category = typeof categories[number]
export const units = ['ea', 'sq ft', 'cu yd', 'hr', 'day', 'lot'] as const
export type Unit = typeof units[number]
export type EstimateItem = { id: number; description: string; category: Category; quantity: number; unit: Unit; rate: number; active: boolean }
export type Estimate = { items: EstimateItem[]; markups: Record<Category, number>; notes: string }
export type EstimateVersion = { number: number; date: string; estimate: Estimate }

const seed: [number, string, Category, number, Unit, number][] = [
  [1000, 'Skid steer and plate compactor', 'Equipment', 3, 'day', 425],
  [1100, 'Site prep, grading and compaction', 'Labour', 32, 'hr', 68],
  [1200, 'Ready-mix concrete for 32′ × 24′ slab', 'Materials', 16, 'cu yd', 218],
  [1210, 'Slab forming, reinforcing and finishing', 'Labour', 64, 'hr', 76],
  [1300, 'Wall framing, roof trusses and sheathing', 'Materials', 1, 'lot', 10480],
  [1310, 'Carpentry and exterior installation', 'Labour', 144, 'hr', 72],
  [1400, 'Asphalt shingles and underlayment', 'Materials', 960, 'sq ft', 3.4],
  [1500, 'Insulated garage door and opener', 'Subcontractors', 1, 'ea', 3500],
  [1600, 'Electrical service, outlets and lighting', 'Subcontractors', 1, 'lot', 4200],
]

export const initialEstimate: Estimate = {
  items: seed.map(([id, description, category, quantity, unit, rate]) => ({ id, description, category, quantity, unit, rate, active: true })),
  markups: { Materials: 15, Labour: 20, Equipment: 12, Subcontractors: 10 },
  notes: 'Estimate assumes clear site access and standard soil conditions. Permits, utility connection fees and landscaping are excluded.',
}

const round = (value: number) => Math.round((value + Number.EPSILON) * 100) / 100
export const money = new Intl.NumberFormat('en-CA', { style: 'currency', currency: 'CAD' }).format
export const quantityLabel = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 }).format

export function itemAmounts(item: EstimateItem, estimate: Estimate) {
  const cost = round(item.quantity * item.rate)
  return { cost, revenue: round(cost * (1 + estimate.markups[item.category] / 100)) }
}

export function totals(estimate: Estimate, category?: Category) {
  const result = estimate.items.reduce((sum, item) => {
    if (!item.active || (category && item.category !== category)) return sum
    const amount = itemAmounts(item, estimate)
    return { cost: round(sum.cost + amount.cost), revenue: round(sum.revenue + amount.revenue) }
  }, { cost: 0, revenue: 0 })
  const profit = round(result.revenue - result.cost)
  return { ...result, profit, margin: result.revenue ? 100 * profit / result.revenue : 0 }
}
