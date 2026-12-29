import { useId, useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import { cn } from "@/utils/cn"

type Side = "top" | "bottom" | "left" | "right"

interface Coords {
  top: number
  left: number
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
  const id = useId()

  const handleOpen = () => {
    const el = triggerRef.current
    if (el) {
      const rect = el.getBoundingClientRect()
      const gap = 8
      if (side === "top") {
        setCoords({ top: rect.top - gap, left: rect.left + rect.width / 2 })
      } else if (side === "bottom") {
        setCoords({ top: rect.bottom + gap, left: rect.left + rect.width / 2 })
      } else if (side === "left") {
        setCoords({ top: rect.top + rect.height / 2, left: rect.left - gap })
      } else {
        setCoords({ top: rect.top + rect.height / 2, left: rect.right + gap })
      }
    }
    setOpen(true)
  }

  const transformBySide: Record<Side, string> = {
    top: "-translate-x-1/2 -translate-y-full",
    bottom: "-translate-x-1/2",
    left: "-translate-x-full -translate-y-1/2",
    right: "-translate-y-1/2",
  }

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
              id={id}
              role="tooltip"
              style={{ top: coords.top, left: coords.left }}
              className={cn(
                "pointer-events-none fixed z-[9999] whitespace-nowrap rounded-lg border border-line/20 bg-ink px-2.5 py-1.5 text-xs font-medium text-bg shadow-lg",
                transformBySide[side],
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
