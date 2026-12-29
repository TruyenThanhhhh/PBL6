import { useMemo } from "react"
import { Link } from "react-router-dom"
import {
  ArrowLeft,
  ChevronRight,
  Info,
  Menu,
} from "lucide-react"
import { InlineEdit } from "@/components/common/InlineEdit"
import { PebbleBrandMark } from "@/components/common/PebbleMascot"
import { OllamaStatusPill, UserProfileMenu } from "@/components/layout/HeaderControls"
import { Button, Tooltip } from "@/components/ui"
import { hasDuplicateName } from "@/features/workspaces/workspace-utils"
import { useAuthSession } from "@/hooks/useAuthSession"
import { updateWorkspaceApi } from "@/services/api"
import { useAppStore } from "@/store/app-store"
import { cn } from "@/utils/cn"

export function AppHeader() {
  const { authenticated } = useAuthSession()
  const setMobile = useAppStore((s) => s.setMobileNavOpen)

  const workspaces = useAppStore((s) => s.workspaces)
  const documents = useAppStore((s) => s.documents)
  const currentWorkspaceId = useAppStore((s) => s.currentWorkspaceId)
  const updateWorkspace = useAppStore((s) => s.updateWorkspace)
  const toast = useAppStore((s) => s.toast)

  const currentWs = useMemo(
    () => workspaces.find((w) => w.id === currentWorkspaceId) ?? workspaces[0],
    [workspaces, currentWorkspaceId],
  )

  const wsDocuments = useMemo(
    () => documents.filter((d) => d.workspaceId === currentWs?.id),
    [documents, currentWs?.id],
  )

  const readyCount = wsDocuments.filter((d) => d.status === "ready").length
  const processingCount = wsDocuments.filter(
    (d) => d.status !== "ready" && d.status !== "failed",
  ).length

  const validateWorkspaceName = (name: string) =>
    hasDuplicateName(
      workspaces.filter((w) => w.id !== currentWs?.id).map((w) => w.name),
      name,
    )
      ? "Đã có không gian cùng tên."
      : null

  return (
    <header className="relative z-30 flex h-14 shrink-0 items-center justify-between gap-3 border-b border-[#EAE2D9] bg-[#FAF8F5]/95 px-4 backdrop-blur-md md:px-5">
      {/* Left: Mobile Menu + Brand Back to Hub + Workspace Name & Doc Status */}
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <Button
          variant="ghost"
          size="icon"
          className="h-8 w-8 shrink-0 md:hidden"
          aria-label="Mở menu điều hướng"
          onClick={() => setMobile(true)}
        >
          <Menu className="h-4 w-4 text-[#231F1D]" />
        </Button>

        <nav aria-label="Breadcrumb" className="flex min-w-0 flex-1 items-center gap-2 text-[13px]">
          <Link
            to="/hub"
            className="group relative inline-flex shrink-0 items-center gap-2 rounded-full py-1 pr-2.5 pl-1.5 font-medium text-[#786F68] transition-all hover:bg-[#EFE8DF] hover:text-[#231F1D]"
            title="Quay lại Hub"
          >
            <ArrowLeft className="h-3.5 w-3.5 text-[#786F68] transition-transform duration-200 group-hover:-translate-x-0.5 group-hover:text-[#C8754B]" />
            <PebbleBrandMark className="h-6.5 w-6.5" />
            <div className="relative flex h-5.5 items-center overflow-hidden">
              <span className="text-[17px] font-extrabold tracking-[-0.03em] text-[#231F1D] transition-all duration-200 ease-out group-hover:-translate-y-full group-hover:opacity-0">
                motivo<span className="text-[#C8754B]">.</span>
              </span>
              <span className="absolute inset-0 flex translate-y-full items-center text-xs font-semibold text-[#C8754B] opacity-0 transition-all duration-200 ease-out group-hover:translate-y-0 group-hover:opacity-100">
                Hub
              </span>
            </div>
          </Link>

          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-[#C5B9AD]" />

          {/* Current Workspace Name + Tooltip info */}
          <div className="flex max-w-[240px] shrink-0 items-center gap-1 sm:max-w-sm md:max-w-md lg:max-w-lg">
            <InlineEdit
              value={currentWs?.name ?? "Workspace"}
              ariaLabel="Tên Workspace"
              validate={validateWorkspaceName}
              onSave={async (next) => {
                if (!currentWs || next === currentWs.name) return
                try {
                  if (authenticated) await updateWorkspaceApi(currentWs.id, next, currentWs.description)
                  updateWorkspace(currentWs.id, { name: next })
                  toast({ title: "Đã đổi tên Workspace", description: next, tone: "success" })
                } catch (err) {
                  toast({
                    title: "Không thể cập nhật Workspace",
                    description: err instanceof Error ? err.message : "Lỗi kết nối backend",
                    tone: "error",
                  })
                }
              }}
              className="truncate rounded-lg px-2 py-0.5 text-[13.5px] font-bold text-[#231F1D] transition-colors hover:bg-[#EFE8DF]"
              inputClassName="h-7 text-xs font-semibold text-[#231F1D]"
            />
            {currentWs ? (
              <Tooltip
                side="bottom"
                content={
                  currentWs.description ||
                  "Chưa có mô tả. Tải tài liệu lên để AI tự động tạo mô tả."
                }
                className="w-72 max-w-[85vw] whitespace-normal rounded-xl px-3 py-2 text-left text-xs leading-relaxed font-normal shadow-lg"
              >
                <button
                  type="button"
                  aria-label="Xem mô tả workspace"
                  className="inline-flex h-5 w-5 shrink-0 cursor-pointer items-center justify-center rounded-full text-[#8D837B] transition-colors hover:bg-[#EFE8DF] hover:text-[#C8754B] focus:outline-hidden"
                >
                  <Info className="h-3.5 w-3.5" />
                </button>
              </Tooltip>
            ) : null}
          </div>

          {/* Sync Status Pill */}
          <div className="hidden shrink-0 items-center gap-1.5 rounded-full border border-[#EAE2D9] bg-white px-2.5 py-0.5 text-xs font-medium text-[#6E655F] shadow-[0_1px_4px_rgba(35,31,29,0.03)] sm:inline-flex">
            <span
              className={cn(
                "h-1.5 w-1.5 rounded-full",
                processingCount > 0 ? "animate-pulse bg-[#DB9226]" : "bg-[#2F855A]",
              )}
            />
            <span>
              {processingCount > 0
                ? `Đang đồng bộ (${processingCount})`
                : `${readyCount} tài liệu`}
            </span>
          </div>
        </nav>
      </div>

      {/* Right: Synchronized Ollama Status Pill + User Profile Pill (identical to Hub) */}
      <div className="flex shrink-0 items-center gap-2 sm:gap-2.5">
        <OllamaStatusPill />
        <UserProfileMenu />
      </div>
    </header>
  )
}
