import { useNavigate } from "react-router-dom"
import {
  Activity,
  Layers,
  LogOut,
  Moon,
  Settings,
  Sliders,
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
      : "Backend đang ngoại tuyến (chế độ mô phỏng). Bấm để kiểm tra."

  return (
    <Tooltip content={tooltipText} side="bottom">
      <button
        type="button"
        onClick={() => navigate("/settings?section=status")}
        data-ollama-state={pillState}
        aria-label={`Trạng thái Ollama: ${activeModelName}`}
        className={cn(
          "hidden h-8 min-w-0 cursor-pointer items-center gap-2 rounded-full border px-3 text-xs shadow-[0_1px_4px_rgba(35,31,29,0.03)] transition-colors md:inline-flex",
          isOllamaOnline
            ? "border-[#E7DED3] bg-white text-[#6E655F] hover:border-[#C8754B]/60 hover:bg-[#FAF6F1]"
            : isBackendOnly
              ? "border-[#F1D59B] bg-[#FEF7E6] text-[#9A6316] hover:border-[#D99B2B]"
              : "border-[#E5DDD4] bg-[#F5F0EA] text-[#786F68] hover:border-[#C7BBB0]",
          className,
        )}
      >
        <span
          className={cn(
            "h-2 w-2 shrink-0 rounded-full",
            isOllamaOnline
              ? "bg-[#2F855A]"
              : isBackendOnly
                ? "bg-[#DB9226]"
                : "bg-[#9E948C]",
          )}
        />
        <span className="font-medium opacity-80">Ollama:</span>
        <span className="max-w-[140px] truncate font-semibold text-[#231F1D]">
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
          className="flex h-8 cursor-pointer items-center gap-2 rounded-full border border-[#E7DED3] bg-white p-0.5 text-left shadow-[0_1px_4px_rgba(35,31,29,0.03)] transition-colors hover:border-[#C8754B]/50 hover:bg-[#F5F0EA] sm:pr-3"
          title="Hồ sơ & Cài đặt hệ thống"
          aria-label="Hồ sơ người dùng"
        >
          <div className="flex h-6.5 w-6.5 items-center justify-center rounded-full bg-[#C8754B] text-xs font-bold text-white">
            {(user?.name || user?.email || "KH").slice(0, 2).toUpperCase()}
          </div>
          <span className="hidden max-w-[140px] truncate text-xs font-semibold text-[#231F1D] sm:inline">
            {user?.name || (authenticated ? "Tài khoản" : "Khách")}
          </span>
        </button>
      }
    >
      <DropdownMenuLabel>
        {authenticated
          ? `${user?.name || user?.email} · Đã đăng nhập`
          : "Chưa đăng nhập · Dữ liệu mô phỏng"}
      </DropdownMenuLabel>
      {authenticated ? (
        <DropdownMenuItem
          icon={<Settings className="h-3.5 w-3.5" />}
          onClick={() => navigate("/settings")}
        >
          Cài đặt tài khoản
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
      <DropdownMenuLabel>Cài đặt hệ thống</DropdownMenuLabel>
      <DropdownMenuItem
        icon={<Activity className="h-3.5 w-3.5" />}
        onClick={() => navigate("/settings?section=status")}
      >
        Trạng thái hệ thống &amp; AI
      </DropdownMenuItem>
      <DropdownMenuItem
        icon={<Sliders className="h-3.5 w-3.5" />}
        onClick={() => navigate("/settings")}
      >
        Cấu hình mô hình LLM &amp; RAG
      </DropdownMenuItem>
      <DropdownMenuItem
        icon={<Layers className="h-3.5 w-3.5" />}
        onClick={() => navigate("/design-system")}
      >
        Giao diện &amp; Design System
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
              navigate("/login")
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
