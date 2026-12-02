export interface MockLoginScheduler {
  schedule: (callback: () => void, delayMs: number) => unknown
  cancel: (handle: unknown) => void
}

const defaultScheduler: MockLoginScheduler = {
  schedule: (callback, delayMs) => setTimeout(callback, delayMs),
  cancel: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
}

export interface MockLoginRunController {
  start: (callback: () => void, delayMs: number) => boolean
  cancel: () => boolean
  isPending: () => boolean
}

/** 예약된 Mock 로그인 콜백을 실행 토큰으로 무효화합니다. */
export function createMockLoginRunController(scheduler: MockLoginScheduler = defaultScheduler): MockLoginRunController {
  let generation = 0
  let pending = false
  let handle: unknown = null

  return {
    start(callback, delayMs) {
      if (pending) return false
      pending = true
      const runGeneration = ++generation
      handle = scheduler.schedule(() => {
        handle = null
        if (!pending || generation !== runGeneration) return
        pending = false
        callback()
      }, delayMs)
      return true
    },
    cancel() {
      const wasPending = pending
      generation += 1
      pending = false
      if (handle !== null) scheduler.cancel(handle)
      handle = null
      return wasPending
    },
    isPending() {
      return pending
    },
  }
}
