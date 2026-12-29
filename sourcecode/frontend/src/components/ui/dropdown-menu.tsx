import {
  cloneElement,
  createContext,
  isValidElement,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactElement,
  type ReactNode,
} from "react"
import { cn } from "@/utils/cn"

const DropdownMenuContext = createContext<{ close: () => void }>({ close: () => {} })

export function DropdownMenu({
  trigger,
  align = "end",
  side = "bottom",
  children,
  className,
  fullWidth = false,
}: {
  trigger: ReactNode
  align?: "start" | "end"
  side?: "bottom" | "top"
  children: ReactNode
  className?: string
  fullWidth?: boolean
}) {
  const [open, setOpen] = useState(false)
  const menuId = useId()
  const containerRef = useRef<HTMLDivElement>(null)
  const triggerWrapRef = useRef<HTMLDivElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const pendingFocusRef = useRef<"first" | "last" | null>(null)

  const focusTrigger = () => {
    const btn = triggerWrapRef.current?.querySelector<HTMLElement>(
      'button, [href], [tabindex]:not([tabindex="-1"])',
    )
    btn?.focus()
  }

  useEffect(() => {
    if (!open) return
    const items = () =>
      Array.from(
        menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not([disabled])') ??
          [],
      )

    if (pendingFocusRef.current) {
      const target = pendingFocusRef.current
      pendingFocusRef.current = null
      const list = items()
      if (list.length > 0) {
        ;(target === "last" ? list[list.length - 1] : list[0]).focus()
      }
    }

    const onMouseDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault()
        setOpen(false)
        focusTrigger()
        return
      }
      if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "Home" || e.key === "End") {
        const list = items()
        if (list.length === 0) return
        e.preventDefault()
        const idx = list.indexOf(document.activeElement as HTMLButtonElement)
        if (e.key === "Home") {
          list[0].focus()
        } else if (e.key === "End") {
          list[list.length - 1].focus()
        } else if (e.key === "ArrowDown") {
          list[(idx + 1) % list.length].focus()
        } else {
          list[(idx <= 0 ? list.length : idx) - 1].focus()
        }
      }
    }
    window.addEventListener("mousedown", onMouseDown)
    window.addEventListener("keydown", onKeyDown)
    return () => {
      window.removeEventListener("mousedown", onMouseDown)
      window.removeEventListener("keydown", onKeyDown)
    }
  }, [open])

  const renderedTrigger = isValidElement(trigger)
    ? cloneElement(trigger as ReactElement<Record<string, unknown>>, {
        "aria-haspopup": "menu",
        "aria-expanded": open,
        "aria-controls": open ? menuId : undefined,
      })
    : trigger

  return (
    <DropdownMenuContext.Provider
      value={{
        close: () => {
          setOpen(false)
          focusTrigger()
        },
      }}
    >
      <div
        ref={containerRef}
        className={cn("relative text-left", fullWidth ? "w-full block" : "inline-block")}
      >
        <div
          ref={triggerWrapRef}
          onClick={() => setOpen((o) => !o)}
          onKeyDown={(e) => {
            if (!open && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
              e.preventDefault()
              pendingFocusRef.current = e.key === "ArrowUp" ? "last" : "first"
              setOpen(true)
            }
          }}
          className={cn(fullWidth ? "w-full flex" : "inline-flex")}
        >
          {renderedTrigger}
        </div>
        {open ? (
          <div
            ref={menuRef}
            id={menuId}
            role="menu"
            aria-orientation="vertical"
            className={cn(
              "absolute z-50 min-w-[200px] max-h-[380px] overflow-y-auto rounded-xl border border-line bg-bg p-1 text-ink shadow-xl",
              side === "top" ? "bottom-[calc(100%+6px)]" : "top-[calc(100%+4px)]",
              align === "end" ? "right-0" : "left-0",
              className,
            )}
          >
            {children}
          </div>
        ) : null}
      </div>
    </DropdownMenuContext.Provider>
  )
}

export function DropdownMenuLabel({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn("px-2.5 py-1 text-[11px] font-medium uppercase tracking-wide text-muted", className)}>
      {children}
    </div>
  )
}

export function DropdownMenuSeparator() {
  return <div className="my-1 h-px bg-line" role="separator" />
}

export function DropdownMenuItem({
  icon,
  shortcut,
  tone = "default",
  disabled = false,
  onClick,
  children,
  className,
}: {
  icon?: ReactNode
  shortcut?: string
  tone?: "default" | "danger"
  disabled?: boolean
  onClick?: () => void
  children: ReactNode
  className?: string
}) {
  const { close } = useContext(DropdownMenuContext)
  return (
    <button
      type="button"
      role="menuitem"
      disabled={disabled}
      onClick={() => {
        if (disabled) return
        onClick?.()
        close()
      }}
      className={cn(
        "flex w-full items-center justify-between gap-3 rounded-md px-2.5 py-1.5 text-left text-sm transition-colors disabled:pointer-events-none disabled:opacity-45",
        tone === "danger"
          ? "text-error hover:bg-error-soft"
          : "text-ink hover:bg-bg-secondary",
        className,
      )}
    >
      {icon || shortcut ? (
        <>
          <span className="flex items-center gap-2 truncate">
            {icon ? <span className="shrink-0 text-muted">{icon}</span> : null}
            <span className="truncate">{children}</span>
          </span>
          {shortcut ? <kbd className="text-[11px] text-muted">{shortcut}</kbd> : null}
        </>
      ) : (
        children
      )}
    </button>
  )
}
