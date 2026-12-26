export interface StreamDeltaBatcher<T> {
  push: (value: T) => void
  flushNow: () => void
  cancel: () => void
}

/**
 * Gom các gói SSE `delta` đến liên tiếp trong buffer và chỉ flush lên React/Zustand
 * tối đa 1 lần mỗi `intervalMs` (mặc định 50ms), đồng bộ theo `requestAnimationFrame`
 * khi trình duyệt hỗ trợ để giữ khung hình mượt 60fps.
 */
export function createStreamDeltaBatcher<T>(
  onFlush: (latest: T) => void,
  intervalMs = 50,
): StreamDeltaBatcher<T> {
  let hasPending = false
  let pendingValue: T | undefined
  let timerId: ReturnType<typeof setTimeout> | null = null
  let rafId: number | null = null
  let lastFlushAt = 0

  const now = () => (typeof performance !== "undefined" ? performance.now() : Date.now())

  const clearScheduled = () => {
    if (timerId !== null) {
      clearTimeout(timerId)
      timerId = null
    }
    if (rafId !== null && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(rafId)
      rafId = null
    }
  }

  const runFlush = () => {
    timerId = null
    rafId = null
    if (!hasPending) return
    const nextValue = pendingValue as T
    hasPending = false
    pendingValue = undefined
    lastFlushAt = now()
    onFlush(nextValue)
  }

  const scheduleFrameOrFlush = () => {
    if (typeof requestAnimationFrame === "function") {
      rafId = requestAnimationFrame(() => {
        runFlush()
      })
    } else {
      runFlush()
    }
  }

  const push = (value: T) => {
    pendingValue = value
    hasPending = true
    if (timerId !== null || rafId !== null) return

    const elapsed = lastFlushAt === 0 ? intervalMs : now() - lastFlushAt
    if (elapsed >= intervalMs) {
      scheduleFrameOrFlush()
    } else {
      const waitMs = Math.max(0, intervalMs - elapsed)
      timerId = setTimeout(() => {
        timerId = null
        scheduleFrameOrFlush()
      }, waitMs)
    }
  }

  const flushNow = () => {
    clearScheduled()
    runFlush()
  }

  const cancel = () => {
    clearScheduled()
    hasPending = false
    pendingValue = undefined
  }

  return { push, flushNow, cancel }
}
