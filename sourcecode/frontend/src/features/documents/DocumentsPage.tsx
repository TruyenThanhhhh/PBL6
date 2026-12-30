import { useEffect, useMemo, useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import {
  Download,
  Eye,
  FileText,
  FolderInput,
  GitCompare,
  MoreHorizontal,
  Search,
  Trash2,
} from "lucide-react"
import { PageHeader } from "@/components/common/PageHeader"
import { ConfirmDialog } from "@/components/common/NameDialog"
import { ExportFormatMenu } from "@/components/common/ExportFormatMenu"
import { InlineEdit } from "@/components/common/InlineEdit"
import { CitationMarkdown } from "@/features/citations/CitationMarkdown"
import {
  Badge,
  Button,
  Dialog,
  DropdownMenu,
  DropdownMenuItem,
  DropdownMenuSeparator,
  EmptyState,
  FormField,
  Input,
  Select,
  StatusBadge,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui"
import { useAppStore } from "@/store/app-store"
import {
  deleteDocumentApi,
  diffWorkspaceDocumentsApi,
  fetchDocumentsPage,
  updateDocumentApi,
} from "@/services/api"
import { getAuthToken } from "@/services/auth-service"
import { formatBytes, formatDate } from "@/utils/format"
import type { KnowledgeDocument } from "@/types"
import { DocumentUploadPanel } from "./DocumentUploadPanel"
import { downloadExtractedText } from "./document-utils"

const DOCUMENTS_PAGE_SIZE = 20

export function DocumentsPage() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const documents = useAppStore((s) => s.documents)
  const workspaces = useAppStore((s) => s.workspaces)
  const notebooks = useAppStore((s) => s.notebooks)
  const currentWorkspaceId = useAppStore((s) => s.currentWorkspaceId)
  const setCurrentWorkspace = useAppStore((s) => s.setCurrentWorkspace)
  const updateDocument = useAppStore((s) => s.updateDocument)
  const deleteDocument = useAppStore((s) => s.deleteDocument)
  const mergeWorkspaceDocumentsFromBackend = useAppStore(
    (s) => s.mergeWorkspaceDocumentsFromBackend,
  )
  const toast = useAppStore((s) => s.toast)
  const status = useAppStore((s) => s.status)

  const activeWs = workspaces.find((w) => w.id === currentWorkspaceId) ?? workspaces[0]
  const activeWsId = activeWs?.id ?? "ws_default"

  const [docPagination, setDocPagination] = useState<{
    workspaceId: string
    items: KnowledgeDocument[]
    total: number
    hasMore: boolean
    offset: number
  } | null>(null)
  const [loadingMoreDocs, setLoadingMoreDocs] = useState(false)

  useEffect(() => {
    if (!activeWsId || !getAuthToken()) return
    let active = true
    fetchDocumentsPage(activeWsId, { limit: DOCUMENTS_PAGE_SIZE, offset: 0 })
      .then((page) => {
        if (!active) return
        // Upsert (replace=false) để KHÔNG cắt cụt Zustand store toàn cục của Chat/Study/Notebooks xuống 20 tài liệu
        mergeWorkspaceDocumentsFromBackend(activeWsId, page.items, false)
        setDocPagination({
          workspaceId: activeWsId,
          items: page.items,
          total: page.total,
          hasMore: page.hasMore,
          offset: page.items.length,
        })
      })
      .catch(() => {
        // Giữ nguyên dữ liệu cục bộ nếu backend tạm thời không phản hồi
      })
    return () => {
      active = false
    }
  }, [activeWsId, mergeWorkspaceDocumentsFromBackend])

  const activeDocPagination =
    docPagination && docPagination.workspaceId === activeWsId ? docPagination : null

  const handleRefreshDocumentsAfterUpload = async (uploadedWsId: string) => {
    if (uploadedWsId !== activeWsId || !getAuthToken()) return
    const targetLimit = Math.max(
      DOCUMENTS_PAGE_SIZE,
      activeDocPagination ? activeDocPagination.items.length + 5 : DOCUMENTS_PAGE_SIZE,
    )
    try {
      const page = await fetchDocumentsPage(activeWsId, {
        limit: targetLimit,
        offset: 0,
      })
      mergeWorkspaceDocumentsFromBackend(activeWsId, page.items, false)
      setDocPagination({
        workspaceId: activeWsId,
        items: page.items,
        total: page.total,
        hasMore: page.hasMore,
        offset: page.items.length,
      })
    } catch {
      // Giữ nguyên trạng thái phân trang hiện tại nếu đồng bộ lỗi
    }
  }

  const handleLoadMoreDocuments = async () => {
    if (!activeDocPagination || !activeDocPagination.hasMore || loadingMoreDocs) return
    setLoadingMoreDocs(true)
    try {
      const page = await fetchDocumentsPage(activeWsId, {
        limit: DOCUMENTS_PAGE_SIZE,
        offset: activeDocPagination.offset,
      })
      mergeWorkspaceDocumentsFromBackend(activeWsId, page.items, false)
      setDocPagination((prev) => {
        if (!prev || prev.workspaceId !== activeWsId) return prev
        const existingIds = new Set(prev.items.map((d) => d.id))
        const appended = page.items.filter((d) => !existingIds.has(d.id))
        const nextItems = [...prev.items, ...appended]
        const nextOffset = prev.offset + page.items.length
        return {
          workspaceId: activeWsId,
          items: nextItems,
          total: page.total,
          hasMore: page.hasMore && nextOffset < page.total,
          offset: nextOffset,
        }
      })
    } catch {
      toast({ title: "Không thể tải thêm tài liệu lúc này", tone: "error" })
    } finally {
      setLoadingMoreDocs(false)
    }
  }

  // Target notebook cho khu vực Upload
  const [uploadNotebookId, setUploadNotebookId] = useState<string>(
    searchParams.get("notebook") ?? "",
  )

  // Bộ lọc danh sách tài liệu tối giản (luôn giới hạn trong activeWsId)
  const [q, setQ] = useState("")
  const [typeFilter, setTypeFilter] = useState<string>("all")
  const [statusFilter, setStatusFilter] = useState<"all" | "ready" | "processing" | "failed">("all")

  // Dialog states
  const [deleteDoc, setDeleteDoc] = useState<KnowledgeDocument | null>(null)
  const [moveDoc, setMoveDoc] = useState<KnowledgeDocument | null>(null)
  const [moveWsId, setMoveWsId] = useState<string>("")
  const [moveNbId, setMoveNbId] = useState<string>("")
  const [diffOpen, setDiffOpen] = useState(false)
  const [diffLoading, setDiffLoading] = useState(false)
  const [diffResult, setDiffResult] = useState<{
    title: string
    markdown: string
    similarityPercent?: number
    totalChanges?: number
  } | null>(null)

  const moveWorkspaceNotebooks = useMemo(() => {
    if (!moveWsId) return []
    return notebooks.filter((n) => n.workspaceId === moveWsId)
  }, [notebooks, moveWsId])

  // Lọc nghiêm ngặt: ưu tiên danh sách đã phân trang riêng của DocumentsPage để không cắt cụt Zustand store toàn cục
  const wsDocuments = useMemo(() => {
    if (activeDocPagination) {
      const storeById = new Map(documents.map((d) => [d.id, d]))
      return activeDocPagination.items
        .map((item) => storeById.get(item.id) ?? item)
        .filter((d) => d.workspaceId === activeWsId)
    }
    return documents.filter((d) => d.workspaceId === activeWsId)
  }, [activeDocPagination, documents, activeWsId])

  const list = useMemo(() => {
    let rows = [...wsDocuments]

    if (q.trim()) {
      const kw = q.trim().toLowerCase()
      rows = rows.filter((d) => d.fileName.toLowerCase().includes(kw))
    }
    if (typeFilter !== "all") {
      if (typeFilter === "xlsx") {
        rows = rows.filter((d) => d.fileType === "xlsx" || d.fileType === "xls")
      } else {
        rows = rows.filter((d) => d.fileType === typeFilter)
      }
    }
    if (statusFilter === "ready") {
      rows = rows.filter((d) => d.status === "ready")
    } else if (statusFilter === "failed") {
      rows = rows.filter((d) => d.status === "failed")
    } else if (statusFilter === "processing") {
      rows = rows.filter((d) => d.status !== "ready" && d.status !== "failed")
    }

    rows.sort((a, b) => b.createdAt.localeCompare(a.createdAt))
    return rows
  }, [wsDocuments, q, typeFilter, statusFilter])

  const openMoveDialog = (doc: KnowledgeDocument) => {
    setMoveDoc(doc)
    setMoveWsId(doc.workspaceId)
    setMoveNbId(doc.notebookId ?? "")
  }

  const handleConfirmMove = async () => {
    if (!moveDoc || !moveWsId) return
    const movedId = moveDoc.id
    const movedAway = moveWsId !== activeWsId
    const nextNotebookId = moveNbId || null
    try {
      if (status.backendOnline && !moveDoc.mock) {
        await updateDocumentApi(movedId, {
          workspaceId: moveWsId,
          notebookId: nextNotebookId,
        })
      }
      updateDocument(movedId, {
        workspaceId: moveWsId,
        notebookId: nextNotebookId,
      })
      if (movedAway) {
        setDocPagination((prev) => {
          if (!prev || prev.workspaceId !== activeWsId) return prev
          const nextItems = prev.items.filter((d) => d.id !== movedId)
          const removed = nextItems.length !== prev.items.length
          if (!removed) return prev
          const nextOffset = Math.max(0, prev.offset - 1)
          const nextTotal = Math.max(0, prev.total - 1)
          return {
            ...prev,
            items: nextItems,
            offset: nextOffset,
            total: nextTotal,
            hasMore: nextOffset < nextTotal,
          }
        })
      }
      toast({
        title: "Đã chuyển vị trí tài liệu",
        tone: "success",
      })
      setMoveDoc(null)
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Vui lòng thử lại sau."
      toast({
        title: "Không thể chuyển vị trí tài liệu trên máy chủ",
        description: msg,
        tone: "error",
      })
    }
  }

  const handleConfirmDelete = async () => {
    if (!deleteDoc) return
    const targetDoc = deleteDoc
    try {
      if (status.backendOnline && !targetDoc.mock) {
        await deleteDocumentApi(targetDoc.id)
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Vui lòng thử lại sau."
      toast({
        title: "Không thể xóa tài liệu trên máy chủ",
        description: msg,
        tone: "error",
      })
      setDeleteDoc(null)
      return
    }
    deleteDocument(targetDoc.id)
    setDocPagination((prev) => {
      if (!prev || prev.workspaceId !== activeWsId) return prev
      const nextItems = prev.items.filter((d) => d.id !== targetDoc.id)
      const removed = nextItems.length !== prev.items.length
      const nextOffset = removed ? Math.max(0, prev.offset - 1) : prev.offset
      const nextTotal = removed ? Math.max(0, prev.total - 1) : prev.total
      return {
        ...prev,
        items: nextItems,
        offset: nextOffset,
        total: nextTotal,
        hasMore: nextOffset < nextTotal,
      }
    })
    toast({
      title: "Đã xóa tài liệu",
      description: targetDoc.fileName,
      tone: "info",
    })
    setDeleteDoc(null)
  }

  const handleDownload = (doc: KnowledgeDocument) => {
    const ok = downloadExtractedText(doc)
    if (!ok) {
      toast({
        title: "Chưa có nội dung văn bản để tải xuống",
        tone: "warning",
      })
    } else {
      toast({
        title: "Đã tải xuống văn bản trích xuất",
        tone: "success",
      })
    }
  }

  const resetFilters = () => {
    setQ("")
    setTypeFilter("all")
    setStatusFilter("all")
  }

  const versionedDocs = useMemo(
    () => wsDocuments.filter((d) => (d.versionNumber ?? 1) > 1 || d.isLatest === false),
    [wsDocuments],
  )

  const handleCompareVersions = async (newDocId?: string, oldDocId?: string) => {
    if (!status.backendOnline) {
      toast({
        title: "Cần kết nối Backend",
        description: "Tính năng đối chiếu phiên bản cần máy chủ Backend đang chạy.",
        tone: "warning",
      })
      return
    }
    setDiffOpen(true)
    setDiffLoading(true)
    setDiffResult(null)
    try {
      const res = await diffWorkspaceDocumentsApi(activeWsId, {
        oldDocumentId: oldDocId,
        newDocumentId: newDocId,
        includeAiSummary: true,
      })
      const oldName = String(res.old_document?.file_name ?? "Bản cũ")
      const oldVer = Number(res.old_document?.version_number ?? 1)
      const newName = String(res.new_document?.file_name ?? "Bản mới")
      const newVer = Number(res.new_document?.version_number ?? 2)
      setDiffResult({
        title: `Đối chiếu ${oldName} (v${oldVer}) -> ${newName} (v${newVer})`,
        markdown: res.markdown,
        similarityPercent: res.similarity_percent,
        totalChanges: res.total_changes,
      })
    } catch (err) {
      setDiffResult({
        title: "Không thể đối chiếu phiên bản",
        markdown: err instanceof Error ? err.message : String(err),
      })
    } finally {
      setDiffLoading(false)
    }
  }

  const renderActionMenu = (doc: KnowledgeDocument) => (
    <DropdownMenu
      portal
      align="end"
      trigger={
        <Button variant="ghost" size="icon" className="h-8 w-8" aria-label={`Thao tác với ${doc.fileName}`}>
          <MoreHorizontal className="h-4 w-4 text-muted" />
        </Button>
      }
    >
      <DropdownMenuItem
        icon={<Eye className="h-3.5 w-3.5" />}
        onClick={() => navigate(`/documents/${doc.id}`)}
      >
        Xem nội dung
      </DropdownMenuItem>
      <DropdownMenuItem
        icon={<FolderInput className="h-3.5 w-3.5" />}
        onClick={() => openMoveDialog(doc)}
      >
        Chuyển không gian làm việc
      </DropdownMenuItem>
      <DropdownMenuItem
        icon={<Download className="h-3.5 w-3.5" />}
        disabled={!doc.extractedText?.trim()}
        onClick={() => handleDownload(doc)}
      >
        Tải xuống văn bản
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuItem
        tone="danger"
        icon={<Trash2 className="h-3.5 w-3.5" />}
        onClick={() => setDeleteDoc(doc)}
      >
        Xóa tài liệu
      </DropdownMenuItem>
    </DropdownMenu>
  )

  return (
    <div className="mx-auto max-w-5xl px-4 py-6 md:px-8">
      <PageHeader
        title="Tài liệu"
        description="Tải lên và quản lý các tài liệu tri thức trong không gian làm việc của bạn."
        actions={
          versionedDocs.length > 0 || wsDocuments.length >= 2 ? (
            <Button
              variant="outline"
              size="sm"
              leftIcon={<GitCompare className="h-3.5 w-3.5 text-[#C8754B]" />}
              onClick={() => void handleCompareVersions()}
            >
              So sánh phiên bản
            </Button>
          ) : undefined
        }
      />

      {/* Khu vực Tải lên tài liệu (tự động gắn vào không gian đang chọn) */}
      <DocumentUploadPanel
        targetWorkspaceId={activeWsId}
        targetNotebookId={uploadNotebookId}
        onTargetWorkspaceChange={setCurrentWorkspace}
        onTargetNotebookChange={setUploadNotebookId}
        onUploaded={(wsId) => void handleRefreshDocumentsAfterUpload(wsId)}
      />

      {/* 3. Bộ lọc tài liệu trong không gian hiện tại */}
      <div className="mb-4 flex flex-wrap items-center gap-2.5">
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted" />
          <Input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Tìm theo tên tài liệu..."
            className="h-8 pl-8 text-xs"
          />
        </div>

        <div className="w-44">
          <Select
            aria-label="Lọc theo loại tệp"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="h-8 text-xs"
          >
            <option value="all">Tất cả định dạng</option>
            <option value="pdf">PDF (.pdf)</option>
            <option value="docx">DOCX (.docx)</option>
            <option value="pptx">PPTX (.pptx)</option>
            <option value="xlsx">Excel (.xlsx, .xls)</option>
            <option value="csv">CSV (.csv)</option>
            <option value="txt">TXT (.txt)</option>
            <option value="md">Markdown (.md)</option>
          </Select>
        </div>

        <div className="w-36">
          <Select
            aria-label="Lọc theo trạng thái"
            value={statusFilter}
            onChange={(e) =>
              setStatusFilter(e.target.value as "all" | "ready" | "processing" | "failed")
            }
            className="h-8 text-xs"
          >
            <option value="all">Mọi trạng thái</option>
            <option value="ready">Sẵn sàng</option>
            <option value="processing">Đang xử lý</option>
            <option value="failed">Lỗi</option>
          </Select>
        </div>
      </div>

      {/* Danh sách tài liệu */}
      {wsDocuments.length === 0 ? (
        <EmptyState
          icon={<FileText className="h-5 w-5" />}
          title={
            activeWs?.name
              ? `Không gian "${activeWs.name}" chưa có tài liệu nào`
              : "Không gian hiện tại chưa có tài liệu nào"
          }
          description="Kéo-thả hoặc chọn tệp ở phía trên để thêm tài liệu vào không gian này, hoặc bấm 'Đổi không gian' để làm việc với tài liệu khác."
        />
      ) : list.length === 0 ? (
        <EmptyState
          icon={<Search className="h-5 w-5" />}
          title="Không tìm thấy tài liệu phù hợp"
          description="Thử thay đổi từ khóa tìm kiếm hoặc đặt lại bộ lọc."
          action={
            <Button variant="outline" size="sm" onClick={resetFilters}>
              Đặt lại bộ lọc
            </Button>
          }
        />
      ) : (
        <div className="motivo-card overflow-hidden">
          <Table>
            <TableHeader>
              <TableRow className="border-b border-line bg-bg-secondary/40 text-xs text-muted">
                <TableHead className="font-semibold text-ink">Tên tài liệu</TableHead>
                <TableHead className="font-semibold text-ink">Định dạng</TableHead>
                <TableHead className="font-semibold text-ink">Không gian</TableHead>
                <TableHead className="font-semibold text-ink">Kích thước</TableHead>
                <TableHead className="font-semibold text-ink">Ngày tải lên</TableHead>
                <TableHead className="font-semibold text-ink">Trạng thái</TableHead>
                <TableHead className="text-right font-semibold text-ink">Thao tác</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.map((d) => {
                const ws = workspaces.find((w) => w.id === d.workspaceId)
                return (
                  <TableRow key={d.id} className="transition-colors hover:bg-bg-hover/60">
                    <TableCell>
                      <div className="flex items-center gap-1.5 max-w-[280px]">
                        <InlineEdit
                          value={d.fileName}
                          ariaLabel="Tên tài liệu"
                          validate={(next) => (!next.trim() ? "Tên tệp không được để trống." : null)}
                          onSave={(next) => {
                            const trimmed = next.trim()
                            if (!trimmed || trimmed === d.fileName) return
                            void (async () => {
                              try {
                                if (status.backendOnline && !d.mock) {
                                  await updateDocumentApi(d.id, { fileName: trimmed })
                                }
                                updateDocument(d.id, { fileName: trimmed })
                                toast({ title: "Đã đổi tên tài liệu", description: trimmed, tone: "success" })
                              } catch (err) {
                                const msg = err instanceof Error ? err.message : "Vui lòng thử lại sau."
                                toast({
                                  title: "Không thể đổi tên tài liệu trên máy chủ",
                                  description: msg,
                                  tone: "error",
                                })
                              }
                            })()
                          }}
                          className="font-semibold text-ink hover:text-[#C8754B] text-xs truncate"
                          inputClassName="text-xs font-semibold text-[#231F1D]"
                        />
                        <button
                          type="button"
                          onClick={() => navigate(`/documents/${d.id}`)}
                          className="shrink-0 p-1 text-muted hover:text-[#C8754B] rounded hover:bg-bg-hover transition-colors"
                          title="Xem nội dung tài liệu"
                          aria-label={`Xem ${d.fileName}`}
                        >
                          <Eye className="h-3.5 w-3.5" />
                        </button>
                        {(d.versionNumber ?? 1) > 1 || d.isLatest === false ? (
                          <Badge tone={d.isLatest === false ? "neutral" : "success"}>
                            v{d.versionNumber ?? 1}
                            {d.isLatest === false ? " · Cũ" : " · Mới nhất"}
                          </Badge>
                        ) : null}
                      </div>
                    </TableCell>
                    <TableCell>
                      <Badge tone="neutral">{d.fileType.toUpperCase()}</Badge>
                    </TableCell>
                    <TableCell className="text-xs text-muted">
                      {ws?.name ?? "—"}
                    </TableCell>
                    <TableCell className="text-xs text-muted">
                      {formatBytes(d.fileSize)}
                    </TableCell>
                    <TableCell className="text-xs text-muted">
                      {formatDate(d.createdAt)}
                    </TableCell>
                    <TableCell>
                      <StatusBadge status={d.status} />
                    </TableCell>
                    <TableCell className="text-right">
                      {renderActionMenu(d)}
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
          {activeDocPagination ? (() => {
            const remainingDocs = Math.max(0, activeDocPagination.total - wsDocuments.length)
            return (
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-bg-secondary/30 px-4 py-2.5 text-xs text-muted">
                <span>
                  Đang hiển thị <strong className="text-ink">{wsDocuments.length}</strong> /{" "}
                  <strong className="text-ink">{Math.max(activeDocPagination.total, wsDocuments.length)}</strong>{" "}
                  tài liệu
                </span>
                {activeDocPagination.hasMore && remainingDocs > 0 ? (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={loadingMoreDocs}
                    onClick={() => void handleLoadMoreDocuments()}
                  >
                    {loadingMoreDocs
                      ? "Đang tải thêm..."
                      : `Tải thêm tài liệu (còn ${remainingDocs})`}
                  </Button>
                ) : null}
              </div>
            )
          })() : null}
        </div>
      )}

      {/* Dialog xác nhận xóa */}
      <ConfirmDialog
        open={Boolean(deleteDoc)}
        title="Xóa tài liệu?"
        description={
          deleteDoc
            ? `Bạn có chắc muốn xóa tài liệu "${deleteDoc.fileName}"?`
            : undefined
        }
        onClose={() => setDeleteDoc(null)}
        onConfirm={handleConfirmDelete}
      />

      {/* Dialog chuyển Workspace / Notebook */}
      <Dialog
        open={Boolean(moveDoc)}
        title="Chuyển không gian tài liệu"
        onClose={() => setMoveDoc(null)}
      >
        <div className="space-y-4">
          <FormField label="Không gian làm việc đích">
            <Select
              value={moveWsId}
              onChange={(e) => {
                setMoveWsId(e.target.value)
                setMoveNbId("")
              }}
            >
              {workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </Select>
          </FormField>

          {moveWorkspaceNotebooks.length > 0 ? (
            <FormField label="Notebook đích (tuỳ chọn)">
              <Select value={moveNbId} onChange={(e) => setMoveNbId(e.target.value)}>
                <option value="">-- Không phân loại vào notebook --</option>
                {moveWorkspaceNotebooks.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.name}
                  </option>
                ))}
              </Select>
            </FormField>
          ) : null}

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" size="sm" onClick={() => setMoveDoc(null)}>
              Hủy
            </Button>
            <Button size="sm" onClick={handleConfirmMove}>
              Xác nhận chuyển
            </Button>
          </div>
        </div>
      </Dialog>

      {/* Dialog đối chiếu thay đổi giữa các phiên bản tài liệu */}
      <Dialog
        open={diffOpen}
        title={diffResult?.title || "Đối chiếu thay đổi phiên bản"}
        onClose={() => setDiffOpen(false)}
      >
        <div className="space-y-4 max-h-[70vh] overflow-y-auto pr-1">
          {diffLoading ? (
            <div className="py-8 text-center text-xs text-muted">
              Đang đối chiếu nội dung giữa các phiên bản...
            </div>
          ) : diffResult ? (
            <>
              <div className="text-xs text-[#231F1D]">
                <CitationMarkdown content={diffResult.markdown} />
              </div>
              <div className="flex justify-end gap-2 border-t border-line pt-3">
                <ExportFormatMenu
                  title={diffResult.title || "Doi_chieu_phien_ban"}
                  content={diffResult.markdown}
                  label="Xuất báo cáo"
                  size="sm"
                />
                <Button variant="outline" size="sm" onClick={() => setDiffOpen(false)}>
                  Đóng
                </Button>
              </div>
            </>
          ) : null}
        </div>
      </Dialog>
    </div>
  )
}
