import {
  Check,
  ChevronDown,
  Cpu,
  MoreHorizontal,
  PanelLeftOpen,
  PanelRightOpen,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react"
import { InlineEdit } from "@/components/common/InlineEdit"
import {
  Button,
  DropdownMenu,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  Tooltip,
} from "@/components/ui"
import type { AIMode, Conversation, HardwareProfileMode, SystemStatus } from "@/types"
import { cn } from "@/utils/cn"
import { ModeSelector } from "./ModeSelector"

export function ChatHeaderBar({
  sourcesOpen,
  onOpenSources,
  documentsCount,
  conversation,
  onRenameInline,
  status,
  switchingProfile,
  onSwitchHardwareProfile,
  aiMode,
  onModeChange,
  citationOpen,
  onToggleCitationOpen,
  citationCount,
  notesCount,
  onCreateConversation,
  onOpenRenameDialog,
  onOpenDeleteDialog,
}: {
  sourcesOpen: boolean
  onOpenSources: () => void
  documentsCount: number
  conversation: Conversation | null
  onRenameInline: (conversationId: string, nextTitle: string) => void
  status: SystemStatus
  switchingProfile: boolean
  onSwitchHardwareProfile: (mode: HardwareProfileMode) => void
  aiMode: AIMode
  onModeChange: (mode: AIMode) => void
  citationOpen: boolean
  onToggleCitationOpen: () => void
  citationCount: number
  notesCount: number
  onCreateConversation: () => void
  onOpenRenameDialog: (conv: Conversation) => void
  onOpenDeleteDialog: (conv: Conversation) => void
}) {
  const activeProfileId = status.hardwareProfile?.activeId ?? "balanced"
  const activeProfileBadge =
    activeProfileId === "eco"
      ? "Eco · Máy yếu"
      : activeProfileId === "performance"
        ? "Hiệu năng cao"
        : "Cân bằng"

  return (
    <header className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-[#DCE7E4] bg-white px-3 md:px-5">
      <div className="flex min-w-0 flex-1 items-center gap-2">
        {!sourcesOpen ? (
          <Tooltip content="Mở danh sách Nguồn tri thức" side="bottom">
            <button
              type="button"
              onClick={onOpenSources}
              className="inline-flex h-7 items-center gap-1 rounded-md border border-[#DCE7E4] bg-[#F7FAF9] px-2 text-[11px] font-medium text-[#172B29] hover:border-[#087F73] hover:text-[#087F73]"
            >
              <PanelLeftOpen className="h-3 w-3" />
              <span>Nguồn ({documentsCount})</span>
            </button>
          </Tooltip>
        ) : (
          <button
            type="button"
            onClick={onOpenSources}
            className="inline-flex h-7 items-center gap-1 rounded-md border border-[#DCE7E4] bg-[#F7FAF9] px-2 text-[11px] font-medium text-[#172B29] lg:hidden"
          >
            <PanelLeftOpen className="h-3 w-3" />
            <span>Nguồn ({documentsCount})</span>
          </button>
        )}

        {conversation ? (
          <div className="min-w-0 max-w-md flex-1">
            <InlineEdit
              value={conversation.title}
              ariaLabel="Tiêu đề cuộc trò chuyện"
              validate={(next) => (!next.trim() ? "Tiêu đề không được để trống." : null)}
              onSave={(next) => onRenameInline(conversation.id, next)}
              className="truncate text-xs font-semibold text-[#172B29]"
            />
          </div>
        ) : (
          <span className="truncate text-xs font-semibold text-[#172B29]">
            Hỏi đáp AI
          </span>
        )}
      </div>

      <div className="flex items-center gap-1.5">
        {status.backendOnline ? (
          <DropdownMenu
            align="end"
            trigger={
              <button
                type="button"
                disabled={switchingProfile}
                title="Tối ưu hiệu năng cho máy yếu / cân bằng / hiệu năng cao"
                className={cn(
                  "hidden h-7 items-center gap-1 rounded-md border px-2 text-[11px] font-medium transition-colors sm:inline-flex",
                  activeProfileId === "eco"
                    ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                    : "border-[#DCE7E4] bg-[#F7FAF9] text-[#172B29] hover:border-[#087F73]",
                )}
              >
                <Cpu className="h-3 w-3 text-[#087F73]" />
                <span>{activeProfileBadge}</span>
                <ChevronDown className="h-2.5 w-2.5 text-[#647C79]" />
              </button>
            }
          >
            <DropdownMenuLabel>Tối ưu phần cứng cục bộ</DropdownMenuLabel>
            <DropdownMenuItem
              icon={
                <Check
                  className={cn(
                    "h-3.5 w-3.5",
                    (status.hardwareProfile?.selectedMode ?? "auto") === "auto"
                      ? "text-[#087F73]"
                      : "opacity-0",
                  )}
                />
              }
              onClick={() => onSwitchHardwareProfile("auto")}
            >
              Tự động nhận diện máy
            </DropdownMenuItem>
            <DropdownMenuItem
              icon={
                <Check
                  className={cn(
                    "h-3.5 w-3.5",
                    status.hardwareProfile?.selectedMode === "eco"
                      ? "text-[#087F73]"
                      : "opacity-0",
                  )}
                />
              }
              onClick={() => onSwitchHardwareProfile("eco")}
            >
              Eco · Máy yếu / RAM ít (Siêu nhanh)
            </DropdownMenuItem>
            <DropdownMenuItem
              icon={
                <Check
                  className={cn(
                    "h-3.5 w-3.5",
                    status.hardwareProfile?.selectedMode === "balanced"
                      ? "text-[#087F73]"
                      : "opacity-0",
                  )}
                />
              }
              onClick={() => onSwitchHardwareProfile("balanced")}
            >
              Cân bằng (Laptop phổ thông)
            </DropdownMenuItem>
            <DropdownMenuItem
              icon={
                <Check
                  className={cn(
                    "h-3.5 w-3.5",
                    status.hardwareProfile?.selectedMode === "performance"
                      ? "text-[#087F73]"
                      : "opacity-0",
                  )}
                />
              }
              onClick={() => onSwitchHardwareProfile("performance")}
            >
              Hiệu năng cao (GPU / nhiều RAM)
            </DropdownMenuItem>
          </DropdownMenu>
        ) : null}

        <ModeSelector value={aiMode} onChange={onModeChange} />

        <Tooltip
          content={citationOpen ? "Ẩn bảng Trích dẫn & Studio" : "Mở Trích dẫn & Ghi chú"}
          side="bottom"
        >
          <button
            type="button"
            onClick={onToggleCitationOpen}
            className={cn(
              "inline-flex h-7 items-center gap-1.5 rounded-md border px-2 text-xs font-medium transition-colors",
              citationOpen
                ? "border-[#087F73] bg-[#087F73] text-white"
                : "border-[#DCE7E4] bg-white text-[#172B29] hover:border-[#087F73]",
            )}
            aria-label="Đóng/mở Context Panel"
          >
            <PanelRightOpen className="h-3 w-3" />
            <span className="hidden sm:inline text-[11px]">
              {citationCount > 0 ? `Bằng chứng (${citationCount})` : `Studio (${notesCount})`}
            </span>
          </button>
        </Tooltip>

        {conversation ? (
          <DropdownMenu
            align="end"
            trigger={
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7 text-[#647C79] hover:bg-[#F1F6F5] hover:text-[#172B29]"
                aria-label="Tùy chọn hội thoại"
              >
                <MoreHorizontal className="h-3.5 w-3.5" />
              </Button>
            }
          >
            <DropdownMenuItem
              icon={<Plus className="h-3.5 w-3.5" />}
              onClick={onCreateConversation}
            >
              Hội thoại mới
            </DropdownMenuItem>
            <DropdownMenuItem
              icon={<Pencil className="h-3.5 w-3.5" />}
              onClick={() => onOpenRenameDialog(conversation)}
            >
              Đổi tên hội thoại
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem
              tone="danger"
              icon={<Trash2 className="h-3.5 w-3.5" />}
              onClick={() => onOpenDeleteDialog(conversation)}
            >
              Xóa cuộc trò chuyện
            </DropdownMenuItem>
          </DropdownMenu>
        ) : null}
      </div>
    </header>
  )
}
