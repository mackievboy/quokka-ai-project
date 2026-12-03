import type { PickupReservationDraft } from '../features/pickupReservation/model'

export interface PickupReservationPreviewResult {
  demoReference: string
  acceptedAt: string
}

export type PickupReservationScenario = 'success' | 'unavailable' | 'server-error'

export class PickupReservationError extends Error {
  readonly kind: 'cancelled' | 'unavailable' | 'server'

  constructor(kind: 'cancelled' | 'unavailable' | 'server') {
    super(kind)
    this.kind = kind
    this.name = 'PickupReservationError'
  }
}

export type PickupReservationRequester = (
  draft: PickupReservationDraft,
  signal?: AbortSignal,
) => Promise<PickupReservationPreviewResult>

function waitForFixture(signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal?.aborted) {
      reject(new PickupReservationError('cancelled'))
      return
    }
    const timer = setTimeout(resolve, 550)
    signal?.addEventListener('abort', () => {
      clearTimeout(timer)
      reject(new PickupReservationError('cancelled'))
    }, { once: true })
  })
}

export function createFixturePickupReservationRequester(
  scenario: PickupReservationScenario = 'success',
): PickupReservationRequester {
  return async (draft, signal) => {
    await waitForFixture(signal)
    if (signal?.aborted) throw new PickupReservationError('cancelled')
    if (scenario === 'unavailable') throw new PickupReservationError('unavailable')
    if (scenario === 'server-error') throw new PickupReservationError('server')
    return {
      demoReference: `DEMO-${draft.truckId}-${draft.date}-${draft.time}`,
      acceptedAt: new Date().toISOString(),
    }
  }
}

// 실제 예약 계약은 날짜·재고·동시성·취소·멱등성 정책 합의 후 이 requester 경계에 구현합니다.
