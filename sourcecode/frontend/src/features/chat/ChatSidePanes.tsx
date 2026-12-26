import { PanelLeftOpen, PanelRightOpen } from "lucide-react"
import { ConfirmDialog, NameDialog } from "@/components/common/NameDialog"
import { Tooltip } from "@/components/ui"
import type { Citation, Conversation, KnowledgeDocument, Note } from "@/types"
import { CitationPanel } from "./CitationPanel"
import { NotebookSourcesPane } from "./NotebookSourcesPane"

export function ChatSourcesSidePane({
  open,
  workspaceId,
  notebookId,
  documents,
  attachedDocIds,
  busy,
  onToggleDoc,
  onSelectAllDocs,
  onClearDocs,
  onAskQuestion,
  onOpen,
  onClose,
}: {
  open: boolean
  workspaceId: string
  notebookId: string | null
  documents: KnowledgeDocument[]
  attachedDocIds: string[]
  busy: boolean
  onToggleDoc: (docId: string) => void
  onSelectAllDocs: () => void
  onClearDocs: () => void
  onAskQuestion: (question: string) => void
  onOpen: () => void
  onClose: () => void
}) {
  if (!open) {
    return (
      <aside className="hidden h-full w-9 shrink-0 flex-col items-center border-r border-[#DCE7E4] bg-[#F7FAF9] py-2.5 lg:flex">
        <Tooltip content="Mở cột Nguồn tri thức" side="right">
          <button
            type="button"
            onClick={onOpen}
            className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#DCE7E4] bg-white text-[#172B29] transition-colors hover:border-[#087F73] hover:text-[#087F73]"
            aria-label="Mở rộng Nguồn tri thức"
          >
            <PanelLeftOpen className="h-3.5 w-3.5" />
          </button>
        </Tooltip>
      </aside>
    )
  }

  return (
    <>
      <div className="hidden h-full w-[250px] shrink-0 lg:flex">
        <NotebookSourcesPane
          workspaceId={workspaceId}
          notebookId={notebookId}
          documents={documents}
          attachedDocIds={attachedDocIds}
          onToggleDoc={onToggleDoc}
          onSelectAllDocs={onSelectAllDocs}
          onClearDocs={onClearDocs}
          onAskQuestion={onAskQuestion}
          onClose={onClose}
          busy={busy}
        />
      </div>
      <div className="fixed inset-0 z-40 flex justify-start lg:hidden">
        <div className="relative z-10 h-full w-72 max-w-[85vw] bg-[#F7FAF9] shadow-xl">
          <NotebookSourcesPane
            workspaceId={workspaceId}
            notebookId={notebookId}
            documents={documents}
            attachedDocIds={attachedDocIds}
            onToggleDoc={onToggleDoc}
            onSelectAllDocs={onSelectAllDocs}
            onClearDocs={onClearDocs}
            onAskQuestion={(q) => {
              onClose()
              onAskQuestion(q)
            }}
            onClose={onClose}
            busy={busy}
          />
        </div>
        <button
          type="button"
          aria-label="Đóng cột nguồn"
          className="fixed inset-0 bg-[#172B29]/30"
          onClick={onClose}
        />
      </div>
    </>
  )
}

export function ChatCitationSidePane({
  open,
  citations,
  workspaceDocuments,
  attachedDocIds,
  notes,
  activeTab,
  onToggleAttachDoc,
  onTabChange,
  onDeleteNote,
  onOpen,
  onClose,
}: {
  open: boolean
  citations: Citation[]
  workspaceDocuments: KnowledgeDocument[]
  attachedDocIds: string[]
  notes: Note[]
  activeTab: "citations" | "notes"
  onToggleAttachDoc: (docId: string) => void
  onTabChange: (tab: "citations" | "notes") => void
  onDeleteNote: (noteId: string) => void
  onOpen: () => void
  onClose: () => void
}) {
  if (!open) {
    return (
      <aside className="hidden h-full w-9 shrink-0 flex-col items-center border-l border-[#DCE7E4] bg-[#F1F6F5] py-2.5 xl:flex">
        <Tooltip content="Mở bảng Ngữ cảnh" side="left">
          <button
            type="button"
            onClick={onOpen}
            className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#DCE7E4] bg-white text-[#172B29] transition-colors hover:border-[#087F73] hover:text-[#087F73]"
            aria-label="Mở rộng Context Panel"
          >
            <PanelRightOpen className="h-3.5 w-3.5" />
          </button>
        </Tooltip>
      </aside>
    )
  }

  return (
    <>
      <div className="hidden h-full w-[30%] min-w-[290px] max-w-[400px] shrink-0 xl:flex">
        <CitationPanel
          citations={citations}
          workspaceDocuments={workspaceDocuments}
          attachedDocIds={attachedDocIds}
          onToggleAttachDoc={onToggleAttachDoc}
          notes={notes}
          activeTab={activeTab}
          onTabChange={onTabChange}
          onDeleteNote={onDeleteNote}
          onClose={onClose}
        />
      </div>
      <div className="fixed inset-0 z-40 flex justify-end xl:hidden">
        <button
          type="button"
          aria-label="Đóng bảng ngữ cảnh"
          className="fixed inset-0 bg-[#172B29]/30"
          onClick={onClose}
        />
        <div className="relative z-10 h-full w-96 max-w-[90vw] bg-[#F7FAF9]">
          <CitationPanel
            citations={citations}
            workspaceDocuments={workspaceDocuments}
            attachedDocIds={attachedDocIds}
            onToggleAttachDoc={onToggleAttachDoc}
            notes={notes}
            activeTab={activeTab}
            onTabChange={onTabChange}
            onDeleteNote={onDeleteNote}
            onClose={onClose}
          />
        </div>
      </div>
    </>
  )
}

export function ChatConversationDialogs({
  renameTarget,
  deleteTarget,
  onCloseRename,
  onSubmitRename,
  onCloseDelete,
  onConfirmDelete,
}: {
  renameTarget: Conversation | null
  deleteTarget: Conversation | null
  onCloseRename: () => void
  onSubmitRename: (name: string) => void
  onCloseDelete: () => void
  onConfirmDelete: () => void
}) {
  return (
    <>
      <NameDialog
        open={Boolean(renameTarget)}
        title="Đổi tên cuộc trò chuyện"
        initialName={renameTarget?.title ?? ""}
        onClose={onCloseRename}
        onSubmit={onSubmitRename}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Xóa cuộc trò chuyện?"
        description={
          deleteTarget
            ? `Bạn có chắc muốn xóa cuộc trò chuyện "${deleteTarget.title}"?`
            : undefined
        }
        onClose={onCloseDelete}
        onConfirm={onConfirmDelete}
      />
    </>
  )
}
