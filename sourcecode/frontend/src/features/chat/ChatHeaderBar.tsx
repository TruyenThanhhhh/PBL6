import {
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
  DropdownMenuSeparator,
  Tooltip,
} from "@/components/ui"
import type { AIMode, Conversation } from "@/types"
import { cn } from "@/utils/cn"
import { ModeSelector } from "./ModeSelector"

export function ChatHeaderBar({
  sourcesOpen,
  onOpenSources,
  documentsCount,
  conversation,
  onRenameInline,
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
  return (
    <header className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-line bg-bg px-3 md:px-5">
      <div className="flex min-w-0 flex-1 items-center gap-2">
        {!sourcesOpen ? (
          <Tooltip content="Mở danh sách Nguồn tri thức" side="bottom">
            <button
              type="button"
              onClick={onOpenSources}
              className="inline-flex h-7 items-center gap-1 rounded-md border border-line bg-bg-secondary px-2 text-[11px] font-medium text-ink transition-colors hover:border-brand hover:text-brand"
            >
              <PanelLeftOpen className="h-3 w-3" />
              <span>Nguồn ({documentsCount})</span>
            </button>
          </Tooltip>
        ) : (
          <button
            type="button"
            onClick={onOpenSources}
            className="inline-flex h-7 items-center gap-1 rounded-md border border-line bg-bg-secondary px-2 text-[11px] font-medium text-ink lg:hidden"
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
              className="truncate text-xs font-semibold text-ink"
            />
          </div>
        ) : (
          <span className="truncate text-xs font-semibold text-ink">
            Hỏi đáp AI
          </span>
        )}
      </div>

      <div className="flex items-center gap-1.5">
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
                ? "border-brand bg-brand text-white"
                : "border-line bg-bg text-ink hover:border-brand hover:text-brand",
            )}
            aria-label="Đóng/mở Context Panel"
          >
            <PanelRightOpen className="h-3 w-3" />
            <span className="hidden text-[11px] sm:inline">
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
                className="h-7 w-7 text-muted hover:bg-bg-hover hover:text-ink"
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
