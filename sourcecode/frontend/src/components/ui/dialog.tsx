import { useEffect, useId, useRef, type ReactNode } from "react"
import { X } from "lucide-react"
import { Button } from "./button"
import { cn } from "@/utils/cn"

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

export function Dialog({
  open,
  title,
  description,
  children,
  footer,
  size = "md",
  onClose,
  className,
}: {
  open: boolean
  title: string
  description?: string
  children: ReactNode
  footer?: ReactNode
  size?: "sm" | "md" | "lg"
  onClose: () => void
  className?: string
}) {
  const titleId = useId()
  const descId = useId()
  const dialogRef = useRef<HTMLDivElement>(null)
  const previousFocusRef = useRef<HTMLElement | null>(null)
  const lastOutsideFocusRef = useRef<HTMLElement | null>(null)
  const onCloseRef = useRef(onClose)

  useEffect(() => {
    onCloseRef.current = onClose
  }, [onClose])

  useEffect(() => {
    if (open) return
    const recordOutsideFocus = () => {
      const active = document.activeElement
      if (
        active instanceof HTMLElement &&
        active !== document.body &&
        !dialogRef.current?.contains(active) &&
        !active.closest(`[data-dialog-id="${titleId}"]`)
      ) {
        lastOutsideFocusRef.current = active
      }
    }
    recordOutsideFocus()
    document.addEventListener("focus", recordOutsideFocus, true)
    document.addEventListener("focusin", recordOutsideFocus, true)
    return () => {
      document.removeEventListener("focus", recordOutsideFocus, true)
      document.removeEventListener("focusin", recordOutsideFocus, true)
    }
  }, [open, titleId])

  useEffect(() => {
    if (!open) return
    const panel = dialogRef.current
    const active = document.activeElement
    const focusAlreadyInsidePanel = Boolean(
      panel && active instanceof HTMLElement && panel.contains(active),
    )

    if (active instanceof HTMLElement && !focusAlreadyInsidePanel) {
      previousFocusRef.current = active
    } else {
      previousFocusRef.current = lastOutsideFocusRef.current
    }

    if (panel && !focusAlreadyInsidePanel) {
      const focusables = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR))
      if (focusables.length > 0) {
        focusables[0].focus()
      } else {
        panel.focus()
      }
    }

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault()
        onCloseRef.current()
        return
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusables = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
        )
        if (focusables.length === 0) {
          e.preventDefault()
          dialogRef.current.focus()
          return
        }
        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        if (e.shiftKey) {
          if (document.activeElement === first || !dialogRef.current.contains(document.activeElement)) {
            e.preventDefault()
            last.focus()
          }
        } else if (
          document.activeElement === last ||
          !dialogRef.current.contains(document.activeElement)
        ) {
          e.preventDefault()
          first.focus()
        }
      }
    }

    window.addEventListener("keydown", onKeyDown)
    return () => {
      window.removeEventListener("keydown", onKeyDown)
      const prev = previousFocusRef.current
      if (prev && prev.isConnected) {
        prev.focus()
      }
    }
  }, [open])

  if (!open) return null

  const sizes = {
    sm: "max-w-sm",
    md: "max-w-md",
    lg: "max-w-xl",
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <button
        type="button"
        tabIndex={-1}
        className="absolute inset-0 bg-ink/30"
        aria-label="Đóng"
        onClick={onClose}
      />
      <div
        ref={dialogRef}
        data-dialog-id={titleId}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descId : undefined}
        tabIndex={-1}
        className={cn(
          "relative z-10 w-full rounded-[10px] border border-line bg-bg p-5 focus:outline-none",
          sizes[size],
          className,
        )}
      >
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            <h2 id={titleId} className="text-base font-semibold text-ink">
              {title}
            </h2>
            {description ? (
              <p id={descId} className="mt-1 text-sm text-muted">
                {description}
              </p>
            ) : null}
          </div>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label="Đóng">
            <X className="h-4 w-4" />
          </Button>
        </div>
        <div>{children}</div>
        {footer ? (
          <div className="mt-5 flex justify-end gap-2 border-t border-line pt-4">{footer}</div>
        ) : null}
      </div>
    </div>
  )
}
