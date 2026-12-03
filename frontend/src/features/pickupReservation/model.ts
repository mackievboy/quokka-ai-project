export interface PickupMenuSelection {
  menuId: string
  quantity: number
}

export interface PickupReservationDraft {
  truckId: string
  date: string
  time: string
  selections: PickupMenuSelection[]
}

export interface PickupReservationIssue {
  field: 'date' | 'time' | 'selections'
  message: string
}

export function validatePickupReservation(draft: PickupReservationDraft): PickupReservationIssue[] {
  const issues: PickupReservationIssue[] = []
  if (!/^\d{4}-\d{2}-\d{2}$/.test(draft.date)) issues.push({ field: 'date', message: '픽업 날짜를 선택해 주세요.' })
  if (!/^\d{2}:\d{2}$/.test(draft.time)) issues.push({ field: 'time', message: '픽업 시간을 선택해 주세요.' })
  const selected = draft.selections.filter((item) => item.quantity > 0)
  if (selected.length === 0) issues.push({ field: 'selections', message: '메뉴를 한 개 이상 선택해 주세요.' })
  if (draft.selections.some((item) => !Number.isInteger(item.quantity) || item.quantity < 0 || item.quantity > 20)) {
    issues.push({ field: 'selections', message: '메뉴 수량은 0개부터 20개까지 선택할 수 있습니다.' })
  }
  return issues
}

export interface PickupReservationRun {
  token: number
  truckId: string
}

export function createPickupReservationCoordinator() {
  let generation = 0
  let pending = false
  let truckId: string | null = null
  return {
    begin(nextTruckId: string): PickupReservationRun | null {
      if (pending) return null
      pending = true
      truckId = nextTruckId
      return { token: ++generation, truckId: nextTruckId }
    },
    accepts(run: PickupReservationRun) {
      return pending && run.token === generation && run.truckId === truckId
    },
    finish(run: PickupReservationRun) {
      if (!this.accepts(run)) return false
      pending = false
      return true
    },
    invalidate(nextTruckId: string | null = null) {
      generation += 1
      pending = false
      truckId = nextTruckId
    },
    isPending: () => pending,
  }
}
