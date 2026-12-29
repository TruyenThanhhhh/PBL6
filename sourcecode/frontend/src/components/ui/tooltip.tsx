import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import { cn } from "@/utils/cn"

type Side = "top" | "bottom" | "left" | "right"

interface Coords {
  top: number
  left: number
}

const VIEWPORT_PAD = 8

function clamp(n: number, min: number, max: number) {
  return Math.min(Math.max(n, min), max)
}

export function Tooltip({
  content,
  side = "top",
  children,
  className,
}: {
  content: ReactNode
  side?: Side
  children: ReactNode
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const [coords, setCoords] = useState<Coords>({ top: 0, left: 0 })
  const triggerRef = useRef<HTMLSpanElement>(null)
  const tooltipRef = useRef<HTMLSpanElement>(null)
  const id = useId()

  const updatePosition = useCallback(() => {
    const el = triggerRef.current
    const tip = tooltipRef.current
    if (!el) return
    const rect = el.getBoundingClientRect()
    const gap = 8
    const vw = window.innerWidth
    const vh = window.innerHeight
    const tipW = tip?.offsetWidth ?? 0
    const tipH = tip?.offsetHeight ?? 0

    let top = 0
    let left = 0
    if (side === "top") {
      top = rect.top - gap - tipH
      left = rect.left + rect.width / 2 - tipW / 2
    } else if (side === "bottom") {
      top = rect.bottom + gap
      left = rect.left + rect.width / 2 - tipW / 2
    } else if (side === "left") {
      top = rect.top + rect.height / 2 - tipH / 2
      left = rect.left - gap - tipW
    } else {
      top = rect.top + rect.height / 2 - tipH / 2
      left = rect.right + gap
    }

    setCoords({
      top: clamp(top, VIEWPORT_PAD, Math.max(VIEWPORT_PAD, vh - tipH - VIEWPORT_PAD)),
      left: clamp(left, VIEWPORT_PAD, Math.max(VIEWPORT_PAD, vw - tipW - VIEWPORT_PAD)),
    })
  }, [side])

  const handleOpen = () => {
    setOpen(true)
  }

  useEffect(() => {
    if (!open) return
    updatePosition()
    const raf = window.requestAnimationFrame(updatePosition)
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false)
      }
    }
    window.addEventListener("scroll", updatePosition, true)
    window.addEventListener("resize", updatePosition)
    window.addEventListener("keydown", onKeyDown)
    return () => {
      window.cancelAnimationFrame(raf)
      window.removeEventListener("scroll", updatePosition, true)
      window.removeEventListener("resize", updatePosition)
      window.removeEventListener("keydown", onKeyDown)
    }
  }, [open, updatePosition])

  return (
    <span
      ref={triggerRef}
      className="relative inline-flex items-center"
      onMouseEnter={handleOpen}
      onMouseLeave={() => setOpen(false)}
      onFocus={handleOpen}
      onBlur={() => setOpen(false)}
    >
      <span aria-describedby={open ? id : undefined} className="inline-flex">
        {children}
      </span>
      {open && typeof document !== "undefined"
        ? createPortal(
            <span
              ref={tooltipRef}
              id={id}
              role="tooltip"
              style={{ top: coords.top, left: coords.left }}
              className={cn(
                "pointer-events-none fixed z-[9999] whitespace-nowrap rounded-lg border border-line/20 bg-ink px-2.5 py-1.5 text-xs font-medium text-bg shadow-lg",
                className,
              )}
            >
              {content}
            </span>,
            document.body,
          )
        : null}
    </span>
  )
}
