import { useEffect, useRef, useState, type ReactNode } from "react"
import { Button } from "@/components/ui"

interface VirtualChunkListProps<T> {
  items: readonly T[]
  itemKey: (item: T) => string
  renderItem: (item: T, index: number) => ReactNode
  estimateItemHeight?: number
  overscan?: number
  maxHeight?: number
  className?: string
  virtualizeThreshold?: number
}

function VirtualizedChunkViewport<T>({
  items,
  itemKey,
  renderItem,
  estimateItemHeight = 76,
  overscan = 6,
  maxHeight = 520,
  className = "",
}: Omit<VirtualChunkListProps<T>, "virtualizeThreshold">) {
  const [scrollTop, setScrollTop] = useState(0)
  const rafRef = useRef<number | null>(null)
  const pendingScrollTopRef = useRef(0)

  useEffect(() => {
    return () => {
      if (rafRef.current !== null && typeof cancelAnimationFrame === "function") {
        cancelAnimationFrame(rafRef.current)
      }
    }
  }, [])

  const totalHeight = items.length * estimateItemHeight
  const clampedScrollTop = Math.min(scrollTop, Math.max(0, totalHeight - maxHeight))
  const startIdx = Math.max(0, Math.floor(clampedScrollTop / estimateItemHeight) - overscan)
  const visibleCount = Math.ceil(maxHeight / estimateItemHeight) + overscan * 2
  const endIdx = Math.min(items.length, startIdx + visibleCount)
  const visibleSlice = items.slice(startIdx, endIdx)
  const offsetY = startIdx * estimateItemHeight

  const handleScroll = (e: React.UIEvent<HTMLDivElement>) => {
    pendingScrollTopRef.current = e.currentTarget.scrollTop
    if (rafRef.current !== null) return
    if (typeof requestAnimationFrame === "function") {
      rafRef.current = requestAnimationFrame(() => {
        rafRef.current = null
        setScrollTop(pendingScrollTopRef.current)
      })
    } else {
      setScrollTop(pendingScrollTopRef.current)
    }
  }

  return (
    <div
      role="region"
      aria-label="Danh sách đoạn trích ảo hóa"
      onScroll={handleScroll}
      className={`overflow-y-auto pr-1 ${className}`}
      style={{ maxHeight }}
      data-virtualized="true"
      data-total-items={items.length}
      data-rendered-items={visibleSlice.length}
    >
      <div style={{ height: totalHeight, position: "relative" }}>
        <ul
          className="space-y-1.5"
          style={{
            position: "absolute",
            top: 0,
            left: 0,
            right: 0,
            transform: `translateY(${offsetY}px)`,
          }}
        >
          {visibleSlice.map((item, offset) => {
            const actualIndex = startIdx + offset
            return (
              <li key={itemKey(item)} style={{ minHeight: estimateItemHeight - 6 }}>
                {renderItem(item, actualIndex)}
              </li>
            )
          })}
        </ul>
      </div>
    </div>
  )
}

/**
 * Danh sách ảo hóa (viewport virtualization) không phụ thuộc thư viện ngoài cho danh sách chunk dài
 * trong khung cuộn cố định (ví dụ sidebar điều hướng > 120–1000 chunks).
 */
export function VirtualChunkList<T>({
  items,
  itemKey,
  renderItem,
  estimateItemHeight = 76,
  overscan = 6,
  maxHeight = 520,
  className = "",
  virtualizeThreshold = 30,
}: VirtualChunkListProps<T>) {
  if (items.length <= virtualizeThreshold) {
    return (
      <ul className={`space-y-1.5 overflow-y-auto pr-1 ${className}`} style={{ maxHeight }}>
        {items.map((item, idx) => (
          <li key={itemKey(item)}>{renderItem(item, idx)}</li>
        ))}
      </ul>
    )
  }

  return (
    <VirtualizedChunkViewport
      items={items}
      itemKey={itemKey}
      renderItem={renderItem}
      estimateItemHeight={estimateItemHeight}
      overscan={overscan}
      maxHeight={maxHeight}
      className={className}
    />
  )
}

function computeInitialWindow(total: number, anchorIndex: number | null | undefined, windowSize: number) {
  if (total <= windowSize) {
    return { start: 0, end: total }
  }
  if (anchorIndex != null && anchorIndex >= 0 && anchorIndex < total) {
    const half = Math.floor(windowSize / 2)
    const start = Math.max(0, Math.min(anchorIndex - half, total - windowSize))
    return { start, end: Math.min(total, start + windowSize) }
  }
  return { start: 0, end: Math.min(total, windowSize) }
}

/**
 * Hiển thị theo cửa sổ trượt (windowed lazy render + IntersectionObserver + content-visibility:auto)
 * cho danh sách chunk Markdown có chiều cao thay đổi (> 120 chunks), luôn giữ đoạn trích mục tiêu
 * trong cửa sổ đầu tiên để không render toàn bộ DOM cùng lúc.
 */
export function WindowedChunkFeed<T>({
  items,
  itemKey,
  renderItem,
  initialWindow = 20,
  step = 20,
  anchorIndex = null,
  resetKey = "",
  className = "space-y-3.5",
}: {
  items: readonly T[]
  itemKey: (item: T) => string
  renderItem: (item: T, index: number) => ReactNode
  initialWindow?: number
  step?: number
  anchorIndex?: number | null
  resetKey?: string
  className?: string
}) {
  const scopeKey = `${resetKey}:${items.length}:${anchorIndex ?? "none"}`
  const [windowState, setWindowState] = useState<{
    scopeKey: string
    start: number
    end: number
  }>(() => ({
    scopeKey,
    ...computeInitialWindow(items.length, anchorIndex, initialWindow),
  }))

  const activeBounds =
    windowState.scopeKey === scopeKey
      ? { start: windowState.start, end: Math.min(items.length, windowState.end) }
      : computeInitialWindow(items.length, anchorIndex, initialWindow)

  const bottomSentinelRef = useRef<HTMLDivElement | null>(null)
  const hasMoreAfter = activeBounds.end < items.length
  const hasMoreBefore = activeBounds.start > 0

  useEffect(() => {
    const sentinel = bottomSentinelRef.current
    if (!sentinel || !hasMoreAfter || typeof IntersectionObserver === "undefined") return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setWindowState((prev) => {
            const base =
              prev.scopeKey === scopeKey
                ? prev
                : { scopeKey, ...computeInitialWindow(items.length, anchorIndex, initialWindow) }
            if (base.end >= items.length) return base
            return {
              scopeKey,
              start: base.start,
              end: Math.min(items.length, base.end + step),
            }
          })
        }
      },
      { rootMargin: "240px 0px" },
    )
    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [hasMoreAfter, scopeKey, items.length, anchorIndex, initialWindow, step])

  const visibleSlice = items.slice(activeBounds.start, activeBounds.end)

  return (
    <div
      className={className}
      data-windowed-feed="true"
      data-total-items={items.length}
      data-rendered-items={visibleSlice.length}
    >
      {hasMoreBefore ? (
        <div className="flex justify-center">
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              setWindowState({
                scopeKey,
                start: Math.max(0, activeBounds.start - step),
                end: activeBounds.end,
              })
            }
          >
            Hiển thị thêm đoạn trước (còn {activeBounds.start} đoạn)
          </Button>
        </div>
      ) : null}

      {visibleSlice.map((item, offset) => {
        const actualIndex = activeBounds.start + offset
        return (
          <div
            key={itemKey(item)}
            className="[content-visibility:auto] [contain-intrinsic-size:auto_180px]"
          >
            {renderItem(item, actualIndex)}
          </div>
        )
      })}

      {hasMoreAfter ? (
        <div ref={bottomSentinelRef} className="flex flex-col items-center gap-2 pt-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              setWindowState({
                scopeKey,
                start: activeBounds.start,
                end: Math.min(items.length, activeBounds.end + step),
              })
            }
          >
            Hiển thị thêm đoạn tiếp theo (còn {items.length - activeBounds.end} đoạn)
          </Button>
        </div>
      ) : null}
    </div>
  )
}
