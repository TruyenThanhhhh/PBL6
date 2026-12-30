import { useNavigate } from "react-router-dom"
import {
  Activity,
  Bot,
  LogOut,
  Moon,
  Settings,
  Sun,
} from "lucide-react"
import {
  DropdownMenu,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  Tooltip,
} from "@/components/ui"
import { useAuthSession } from "@/hooks/useAuthSession"
import { logout } from "@/services/auth-service"
import { useAppStore } from "@/store/app-store"
import { cn } from "@/utils/cn"

/**
 * Shared synchronized Ollama / LLM status pill used across Hub and Studio headers.
 * Reflects real backend/Ollama connectivity AND the user's selected active model identically everywhere.
 */
export function OllamaStatusPill({ className }: { className?: string }) {
  const navigate = useNavigate()
  const status = useAppStore((s) => s.status)
  const localLlmModel = useAppStore((s) => s.localLlmModel)

  const isOllamaOnline = Boolean(status.backendOnline && status.ollamaRunning)
  const isBackendOnly = Boolean(status.backendOnline && !status.ollamaRunning)
  const pillState = isOllamaOnline ? "online" : isBackendOnly ? "degraded" : "offline"

  const activeModelName = !status.backendOnline
    ? "Ngoại tuyến"
    : !status.ollamaRunning
      ? "Chưa chạy"
      : !localLlmModel || localLlmModel === "auto"
        ? status.ollamaModels[0] || "Tự động (Smart)"
        : localLlmModel

  const tooltipText = isOllamaOnline
    ? "Ollama đang hoạt động. Bấm để cấu hình mô hình."
    : isBackendOnly
      ? "Backend trực tuyến nhưng Ollama chưa chạy. Bấm để kiểm tra."
      : "Backend đang ngoại tuyến (chế độ dùng thử). Bấm để kiểm tra."

  return (
    <Tooltip content={tooltipText} side="bottom">
      <button
        type="button"
        onClick={() => navigate("/settings?section=system")}
        data-ollama-state={pillState}
        aria-label={`Trạng thái Ollama: ${activeModelName}`}
        className={cn(
          "hidden h-8 min-w-0 cursor-pointer items-center gap-2 rounded-full border px-3 text-xs shadow-[0_1px_4px_rgba(35,31,29,0.04)] transition-colors md:inline-flex",
          isOllamaOnline
            ? "border-line bg-bg text-muted hover:border-brand/60 hover:bg-bg-hover"
            : isBackendOnly
              ? "border-warning/40 bg-warning-soft text-warning hover:border-warning/70"
              : "border-line bg-bg-secondary text-muted hover:border-muted/50",
          className,
        )}
      >
        <span
          className={cn(
            "h-2 w-2 shrink-0 rounded-full",
            isOllamaOnline
              ? "bg-success"
              : isBackendOnly
                ? "bg-warning"
                : "bg-muted/70",
          )}
        />
        <span className="font-medium opacity-80">Ollama:</span>
        <span className="max-w-[140px] truncate font-semibold text-ink">
          {activeModelName}
        </span>
      </button>
    </Tooltip>
  )
}

/**
 * Shared synchronized User Profile pill & dropdown menu used across Hub and Studio headers.
 */
export function UserProfileMenu() {
  const navigate = useNavigate()
  const { user, authenticated } = useAuthSession()
  const theme = useAppStore((s) => s.theme)
  const setTheme = useAppStore((s) => s.setTheme)
  const toast = useAppStore((s) => s.toast)

  return (
    <DropdownMenu
      align="end"
      trigger={
        <button
          type="button"
          className="flex h-8 cursor-pointer items-center gap-2 rounded-full border border-line bg-bg p-0.5 text-left shadow-[0_1px_4px_rgba(35,31,29,0.04)] transition-colors hover:border-brand/50 hover:bg-bg-hover sm:pr-3"
          title="Hồ sơ & Cài đặt hệ thống"
          aria-label="Hồ sơ người dùng"
        >
          <div className="flex h-6.5 w-6.5 items-center justify-center rounded-full bg-brand text-xs font-bold text-white">
            {(user?.name || user?.email || "KH").slice(0, 2).toUpperCase()}
          </div>
          <span className="hidden max-w-[140px] truncate text-xs font-semibold text-ink sm:inline">
            {user?.name || (authenticated ? "Tài khoản" : "Khách")}
          </span>
        </button>
      }
    >
      <DropdownMenuLabel>
        {authenticated
          ? `${user?.name || user?.email} · Đã đăng nhập`
          : "Chưa đăng nhập · Chế độ dùng thử"}
      </DropdownMenuLabel>
      {authenticated ? (
        <DropdownMenuItem
          icon={<Settings className="h-3.5 w-3.5" />}
          onClick={() => navigate("/settings?section=account")}
        >
          Tài khoản &amp; Hồ sơ
        </DropdownMenuItem>
      ) : (
        <DropdownMenuItem
          icon={<Settings className="h-3.5 w-3.5" />}
          onClick={() => navigate("/login")}
        >
          Đăng nhập / Đăng ký
        </DropdownMenuItem>
      )}

      <DropdownMenuSeparator />
      <DropdownMenuLabel>Cài đặt nhanh</DropdownMenuLabel>
      <DropdownMenuItem
        icon={<Bot className="h-3.5 w-3.5" />}
        onClick={() => navigate("/settings?section=ai")}
      >
        Mô hình AI
      </DropdownMenuItem>
      <DropdownMenuItem
        icon={<Activity className="h-3.5 w-3.5" />}
        onClick={() => navigate("/settings?section=system")}
      >
        Giao diện &amp; Hệ thống
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuItem
        icon={
          theme === "dark" ? (
            <Sun className="h-3.5 w-3.5" />
          ) : (
            <Moon className="h-3.5 w-3.5" />
          )
        }
        onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
      >
        {theme === "dark" ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối"}
      </DropdownMenuItem>
      {authenticated ? (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            icon={<LogOut className="h-3.5 w-3.5" />}
            onClick={async () => {
              const revoked = await logout()
              navigate("/")
              if (!revoked) {
                toast({ title: "Chưa thu hồi được phiên trên máy chủ", tone: "warning" })
              }
            }}
          >
            Đăng xuất
          </DropdownMenuItem>
        </>
      ) : null}
    </DropdownMenu>
  )
}
