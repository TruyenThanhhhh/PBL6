import {
  cloneElement,
  createContext,
  isValidElement,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactElement,
  type ReactNode,
} from "react"
import { createPortal } from "react-dom"
import { cn } from "@/utils/cn"

const DropdownMenuContext = createContext<{ close: () => void }>({ close: () => {} })

export function DropdownMenu({
  trigger,
  align = "end",
  side = "bottom",
  children,
  className,
  fullWidth = false,
  portal = false,
}: {
  trigger: ReactNode
  align?: "start" | "end"
  side?: "bottom" | "top"
  children: ReactNode
  className?: string
  fullWidth?: boolean
  portal?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [portalStyle, setPortalStyle] = useState<CSSProperties | null>(null)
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

  useLayoutEffect(() => {
    if (!portal || !open || !triggerWrapRef.current) return
    const rect = triggerWrapRef.current.getBoundingClientRect()
    const spaceBelow = window.innerHeight - rect.bottom
    const openUp = side === "top" || (spaceBelow < 220 && rect.top > 220)
    const nextStyle: CSSProperties = { position: "fixed" }
    if (align === "end") {
      nextStyle.right = Math.max(8, window.innerWidth - rect.right)
    } else {
      nextStyle.left = Math.max(8, rect.left)
    }
    if (openUp) {
      nextStyle.bottom = Math.max(8, window.innerHeight - rect.top + 6)
    } else {
      nextStyle.top = Math.max(8, rect.bottom + 4)
    }
    setPortalStyle(nextStyle)
  }, [portal, open, align, side])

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
      const target = e.target as Node
      if (
        containerRef.current &&
        !containerRef.current.contains(target) &&
        !(menuRef.current && menuRef.current.contains(target))
      ) {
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
    const onResize = () => {
      if (portal) setOpen(false)
    }
    const onScroll = (e: Event) => {
      if (!portal) return
      const target = e.target as Node | null
      if (target && menuRef.current && menuRef.current.contains(target)) return
      setOpen(false)
    }
    window.addEventListener("mousedown", onMouseDown)
    window.addEventListener("keydown", onKeyDown)
    if (portal) {
      window.addEventListener("resize", onResize)
      window.addEventListener("scroll", onScroll, true)
    }
    return () => {
      window.removeEventListener("mousedown", onMouseDown)
      window.removeEventListener("keydown", onKeyDown)
      if (portal) {
        window.removeEventListener("resize", onResize)
        window.removeEventListener("scroll", onScroll, true)
      }
    }
  }, [open, portal])

  const renderedTrigger = isValidElement(trigger)
    ? cloneElement(trigger as ReactElement<Record<string, unknown>>, {
        "aria-haspopup": "menu",
        "aria-expanded": open,
        "aria-controls": open ? menuId : undefined,
      })
    : trigger

  const menuElement = open ? (
    <div
      ref={menuRef}
      id={menuId}
      role="menu"
      aria-orientation="vertical"
      style={portal ? portalStyle ?? { visibility: "hidden", position: "fixed" } : undefined}
      className={cn(
        "z-50 min-w-[200px] max-h-[380px] overflow-y-auto rounded-xl border border-line bg-bg p-1 text-ink shadow-xl",
        !portal && "absolute",
        !portal && (side === "top" ? "bottom-[calc(100%+6px)]" : "top-[calc(100%+4px)]"),
        !portal && (align === "end" ? "right-0" : "left-0"),
        className,
      )}
    >
      {children}
    </div>
  ) : null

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
        {portal && typeof document !== "undefined"
          ? menuElement
            ? createPortal(menuElement, document.body)
            : null
          : menuElement}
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
