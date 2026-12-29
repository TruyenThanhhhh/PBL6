import { useCallback, useEffect, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import Markdown from "react-markdown"
import remarkGfm from "remark-gfm"
import {
  BookOpenCheck,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  ExternalLink,
  FileText,
  Globe,
  Loader2,
  NotebookPen,
  PanelRightClose,
  Quote,
  StickyNote,
  Trash2,
  Volume2,
  VolumeX,
  X,
} from "lucide-react"
import { Badge, Button, EmptyState, Tooltip } from "@/components/ui"
import { ExportFormatMenu } from "@/components/common/ExportFormatMenu"
import { WindowedChunkFeed } from "@/components/common/VirtualChunkList"
import { fetchDocumentChunks, type DocumentChunkRecord } from "@/services/api"
import { buildSourceViewerHref, resolveCitationEvidence } from "@/services/source-service"
import { useAppStore } from "@/store/app-store"
import type { Citation, EvidenceItem, KnowledgeDocument, Note } from "@/types"
import { formatDate } from "@/utils/format"
import { cn } from "@/utils/cn"
import { toSafeHttpUrl } from "@/utils/url"

export function CitationPanel({
  citations,
  workspaceDocuments,
  notes = [],
  activeTab: controlledTab,
  onTabChange,
  onDeleteNote,
  onClose,
}: {
  citations: Citation[]
  workspaceDocuments: KnowledgeDocument[]
  attachedDocIds?: string[]
  onToggleAttachDoc?: (docId: string) => void
  notes?: Note[]
  activeTab?: "citations" | "notes"
  onTabChange?: (tab: "citations" | "notes") => void
  onDeleteNote?: (noteId: string) => void
  onClose: () => void
}) {
  const navigate = useNavigate()
  const activeCitation = useAppStore((s) => s.activeCitation)
  const setActiveCitation = useAppStore((s) => s.setActiveCitation)
  const toast = useAppStore((s) => s.toast)

  const [internalTab, setInternalTab] = useState<"citations" | "notes">("citations")
  const tab = controlledTab ?? internalTab
  const setTab = (next: "citations" | "notes") => {
    if (onTabChange) onTabChange(next)
    setInternalTab(next)
  }

  const [expandedRefIds, setExpandedRefIds] = useState<Record<number, boolean>>({})
  const [copiedKey, setCopiedKey] = useState<string | null>(null)
  const [speakingKey, setSpeakingKey] = useState<string | null>(null)

  // In-place Context Reader Drawer (xem ngữ cảnh cả trang/chunk kế bên mà không rời Chat)
  const [contextEvidence, setContextEvidence] = useState<EvidenceItem | null>(null)
  const [contextChunks, setContextChunks] = useState<DocumentChunkRecord[]>([])
  const [contextLoading, setContextLoading] = useState(false)
  const readerReqIdRef = useRef(0)
  const readerAbortRef = useRef<AbortController | null>(null)
  const readerDialogRef = useRef<HTMLDivElement>(null)
  const readerPrevFocusRef = useRef<HTMLElement | null>(null)

  const closeInPlaceReader = useCallback(() => {
    readerReqIdRef.current += 1
    readerAbortRef.current?.abort()
    readerAbortRef.current = null
    setContextEvidence(null)
    setContextLoading(false)
  }, [])

  useEffect(() => {
    if (!contextEvidence) return
    const panel = readerDialogRef.current
    const active = document.activeElement
    if (active instanceof HTMLElement && (!panel || !panel.contains(active))) {
      readerPrevFocusRef.current = active
    }
    const focusSelector =
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    if (panel && (!active || !panel.contains(active))) {
      const focusables = Array.from(panel.querySelectorAll<HTMLElement>(focusSelector))
      ;(focusables[0] ?? panel).focus()
    }

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault()
        closeInPlaceReader()
        return
      }
      if (e.key === "Tab" && readerDialogRef.current) {
        const focusables = Array.from(
          readerDialogRef.current.querySelectorAll<HTMLElement>(focusSelector),
        )
        if (focusables.length === 0) {
          e.preventDefault()
          readerDialogRef.current.focus()
          return
        }
        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        if (e.shiftKey) {
          if (
            document.activeElement === first ||
            !readerDialogRef.current.contains(document.activeElement)
          ) {
            e.preventDefault()
            last.focus()
          }
        } else if (
          document.activeElement === last ||
          !readerDialogRef.current.contains(document.activeElement)
        ) {
          e.preventDefault()
          first.focus()
        }
      }
    }

    window.addEventListener("keydown", onKeyDown)
    return () => {
      window.removeEventListener("keydown", onKeyDown)
      const prev = readerPrevFocusRef.current
      if (prev && prev.isConnected) {
        prev.focus()
      }
    }
  }, [contextEvidence, closeInPlaceReader])

  useEffect(() => {
    return () => {
      readerAbortRef.current?.abort()
      readerAbortRef.current = null
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel()
      }
    }
  }, [])

  useEffect(() => {
    const onStudioTab = (ev: Event) => {
      const detail = (ev as CustomEvent<string>).detail
      if (detail === "citations" || detail === "notes") {
        if (onTabChange) onTabChange(detail)
        setInternalTab(detail)
      }
    }
    window.addEventListener("studio-context-tab", onStudioTab)
    return () => {
      window.removeEventListener("studio-context-tab", onStudioTab)
    }
  }, [onTabChange])

  const handleToggleSpeak = (key: string, text: string) => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      toast({ title: "Trình duyệt chưa hỗ trợ đọc giọng nói offline", tone: "warning" })
      return
    }
    if (speakingKey === key) {
      window.speechSynthesis.cancel()
      setSpeakingKey(null)
      return
    }
    window.speechSynthesis.cancel()
    const cleanSpeech = text
      .replace(/[#*`>|_[\]]+/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 1800)
    if (!cleanSpeech) return
    const utter = new SpeechSynthesisUtterance(cleanSpeech)
    utter.lang = "vi-VN"
    utter.rate = 1.05
    utter.onend = () => setSpeakingKey(null)
    utter.onerror = () => setSpeakingKey(null)
    setSpeakingKey(key)
    window.speechSynthesis.speak(utter)
  }

  const renderHighlightedChunk = (chunkText: string, snippet?: string) => {
    const cleanSnip = (snippet || "").replace(/\.\.\.$/, "").trim()
    if (!cleanSnip || cleanSnip.length < 18) {
      return <Markdown remarkPlugins={[remarkGfm]}>{chunkText}</Markdown>
    }
    const probe = cleanSnip.slice(0, 90)
    const idx = chunkText.toLowerCase().indexOf(probe.toLowerCase())
    if (idx === -1) {
      return <Markdown remarkPlugins={[remarkGfm]}>{chunkText}</Markdown>
    }
    const matchEnd = Math.min(chunkText.length, idx + cleanSnip.length)
    const before = chunkText.slice(0, idx)
    const hit = chunkText.slice(idx, matchEnd)
    const after = chunkText.slice(matchEnd)
    return (
      <div className="whitespace-pre-wrap text-[13.5px] leading-relaxed text-[#231F1D]">
        {before}
        <mark className="rounded bg-amber-200/85 px-1 py-0.5 font-medium text-[#231F1D]">
          {hit}
        </mark>
        {after}
      </div>
    )
  }

  const onTabChangeRef = useRef(onTabChange)
  useEffect(() => {
    onTabChangeRef.current = onTabChange
  }, [onTabChange])

  const [prevActiveCitation, setPrevActiveCitation] = useState(activeCitation)
  if (activeCitation !== prevActiveCitation) {
    setPrevActiveCitation(activeCitation)
    if (activeCitation != null) {
      setExpandedRefIds((prev) => ({ ...prev, [activeCitation]: true }))
      if (!onTabChange) {
        setInternalTab("citations")
      }
    }
  }

  useEffect(() => {
    if (activeCitation != null) {
      onTabChangeRef.current?.("citations")
      const rafId = window.requestAnimationFrame(() => {
        const el = document.getElementById(`citation-card-${activeCitation}`)
        if (el) {
          el.scrollIntoView({ behavior: "smooth", block: "nearest" })
        }
      })
      return () => window.cancelAnimationFrame(rafId)
    }
  }, [activeCitation])

  const evidences = citations.map((c) => resolveCitationEvidence(c, workspaceDocuments))

  const handleToggleExpand = (refId: number) => {
    setExpandedRefIds((prev) => ({ ...prev, [refId]: !prev[refId] }))
  }

  const handleCopyText = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      setCopiedKey(key)
      window.setTimeout(() => setCopiedKey(null), 1600)
      toast({ title: "Đã sao chép nội dung", tone: "success" })
    } catch {
      toast({ title: "Không thể sao chép tự động", tone: "warning" })
    }
  }

  const handleOpenInPlaceReader = async (evidence: EvidenceItem) => {
    if (!evidence.citation.documentId) return
    readerAbortRef.current?.abort()
    const controller = new AbortController()
    readerAbortRef.current = controller
    const reqId = ++readerReqIdRef.current

    setContextEvidence(evidence)
    setContextLoading(true)
    setContextChunks([])
    try {
      const pageNum = evidence.pageNumber ?? undefined
      const res = await fetchDocumentChunks(evidence.citation.documentId, pageNum, controller.signal)
      if (reqId !== readerReqIdRef.current || controller.signal.aborted) return
      setContextChunks(res.chunks ?? [])
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return
      if (reqId !== readerReqIdRef.current) return
      setContextChunks([])
    } finally {
      if (reqId === readerReqIdRef.current) {
        if (readerAbortRef.current === controller) {
          readerAbortRef.current = null
        }
        setContextLoading(false)
      }
    }
  }

  return (
    <aside className="flex h-full w-full flex-col border-l border-[#EAE2D9] bg-[#F5F0EA] text-[#231F1D]">
      {/* Header + Tabs Bằng chứng / Ghi chú Studio */}
      <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-[#EAE2D9] px-3">
        <div className="flex items-center gap-1 rounded-lg bg-[#E9F1EF] p-0.5">
          <button
            type="button"
            onClick={() => setTab("citations")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11px] font-semibold transition-all",
              tab === "citations"
                ? "bg-white text-[#C8754B] shadow-2xs"
                : "text-[#786F68] hover:text-[#231F1D]",
            )}
          >
            <Quote className="h-3 w-3" />
            <span>Trích dẫn ({evidences.length})</span>
          </button>
          <button
            type="button"
            onClick={() => setTab("notes")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11px] font-semibold transition-all",
              tab === "notes"
                ? "bg-white text-[#C8754B] shadow-2xs"
                : "text-[#786F68] hover:text-[#231F1D]",
            )}
          >
            <StickyNote className="h-3 w-3" />
            <span>Ghi chú ({notes.length})</span>
          </button>
        </div>

        <Tooltip content="Đóng bảng bên phải" side="left">
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng bảng bằng chứng"
            className="inline-flex h-7 w-7 items-center justify-center rounded-md text-[#786F68] transition hover:bg-white hover:text-[#231F1D]"
          >
            <PanelRightClose className="h-3.5 w-3.5" />
          </button>
        </Tooltip>
      </div>

      {/* Nội dung Panel */}
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {tab === "citations" ? (
          evidences.length === 0 ? (
            <div className="py-8">
              <EmptyState
                compact
                icon={<Quote className="h-5 w-5 text-[#C8754B]" />}
                title="Chưa có đoạn trích dẫn"
                description="Khi bạn đặt câu hỏi và AI trích xuất thông tin từ tài liệu, toàn bộ đoạn gốc kèm số trang sẽ hiển thị đầy đủ tại đây để bạn đối chiếu."
              />
            </div>
          ) : (
            <div className="space-y-2.5">
              {evidences.map((ev) => {
                const refId = ev.citation.refId
                const isActive = activeCitation === refId
                const fullText = (ev.fullText || ev.citation.fullText || ev.snippet || "").trim()
                const hasLongContent = fullText.length > ev.snippet.length + 20 || fullText.length > 260
                const isExpanded = Boolean(expandedRefIds[refId] ?? (isActive || evidences.length === 1))
                const isWeb = ev.source.kind === "web"

                return (
                  <article
                    key={refId}
                    id={`citation-card-${refId}`}
                    className={cn(
                      "rounded-xl border bg-white p-3 transition-all",
                      isActive
                        ? "border-[#C8754B] ring-2 ring-[#C8754B]/15 shadow-xs"
                        : "border-[#EAE2D9] hover:border-[#C8754B]/40",
                    )}
                  >
                    {/* Header thẻ nguồn */}
                    <div
                      role="button"
                      tabIndex={0}
                      onClick={() => setActiveCitation(refId)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") setActiveCitation(refId)
                      }}
                      className="flex cursor-pointer items-start justify-between gap-2"
                    >
                      <div className="flex min-w-0 items-start gap-2">
                        <span
                          className={cn(
                            "mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-bold",
                            isActive
                              ? "bg-[#C8754B] text-white"
                              : "bg-[#F9EBE2] text-[#C8754B]",
                          )}
                        >
                          {refId}
                        </span>
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            {isWeb ? (
                              <Globe className="h-3.5 w-3.5 shrink-0 text-[#C8754B]" />
                            ) : (
                              <FileText className="h-3.5 w-3.5 shrink-0 text-[#C8754B]" />
                            )}
                            <span className="truncate text-[12px] font-semibold text-[#231F1D]">
                              {ev.source.title}
                            </span>
                          </div>
                          <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10.5px] text-[#786F68]">
                            {ev.pageLabel ? (
                              <Badge tone="neutral" className="px-1.5 py-0 text-[10px]">
                                {ev.pageLabel}
                              </Badge>
                            ) : null}
                            {ev.citation.chunkIndex != null ? (
                              <span>Đoạn #{ev.citation.chunkIndex}</span>
                            ) : null}
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-0.5">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            handleToggleSpeak(`cite-${refId}`, fullText)
                          }}
                          title={speakingKey === `cite-${refId}` ? "Dừng đọc" : "Nghe đọc đoạn trích dẫn (Offline)"}
                          className={cn(
                            "inline-flex h-6 w-6 shrink-0 items-center justify-center rounded transition-colors",
                            speakingKey === `cite-${refId}`
                              ? "bg-[#F9EBE2] text-[#C8754B]"
                              : "text-[#786F68] hover:bg-[#F5F0EA] hover:text-[#231F1D]",
                          )}
                        >
                          {speakingKey === `cite-${refId}` ? (
                            <VolumeX className="h-3 w-3" />
                          ) : (
                            <Volume2 className="h-3 w-3" />
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            void handleCopyText(`cite-${refId}`, fullText)
                          }}
                          title="Chép đoạn trích dẫn"
                          className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded text-[#786F68] hover:bg-[#F5F0EA] hover:text-[#231F1D]"
                        >
                          {copiedKey === `cite-${refId}` ? (
                            <Check className="h-3 w-3 text-[#C8754B]" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                        </button>
                      </div>
                    </div>

                    {/* Đoạn bằng chứng đầy đủ (không còn bị cắt cụt 200 ký tự!) */}
                    <div className="mt-2.5 rounded-lg border border-[#EAE2D9]/80 bg-[#FDF7F3] px-2.5 py-2">
                      {isExpanded ? (
                        <div className="markdown-body max-h-[340px] overflow-y-auto pr-1 text-[12.5px] leading-relaxed text-[#231F1D]">
                          <Markdown remarkPlugins={[remarkGfm]}>{fullText}</Markdown>
                        </div>
                      ) : (
                        <p className="text-[12px] leading-relaxed text-[#231F1D]/90 whitespace-pre-line">
                          {ev.snippet}
                        </p>
                      )}
                    </div>

                    {/* Thanh hành động thẻ trích dẫn */}
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-1.5 pt-0.5">
                      <div className="flex items-center gap-1.5">
                        {hasLongContent ? (
                          <button
                            type="button"
                            onClick={() => handleToggleExpand(refId)}
                            className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-[#C8754B] hover:bg-[#F9EBE2]"
                          >
                            {isExpanded ? (
                              <>
                                <ChevronUp className="h-3 w-3" />
                                <span>Thu gọn</span>
                              </>
                            ) : (
                              <>
                                <ChevronDown className="h-3 w-3" />
                                <span>Đọc toàn đoạn</span>
                              </>
                            )}
                          </button>
                        ) : null}

                        {!isWeb && ev.citation.documentId ? (
                          <button
                            type="button"
                            onClick={() => void handleOpenInPlaceReader(ev)}
                            className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-[#231F1D] hover:bg-[#F5F0EA] hover:text-[#C8754B]"
                          >
                            <BookOpenCheck className="h-3 w-3 text-[#C8754B]" />
                            <span>Xem ngữ cảnh trang</span>
                          </button>
                        ) : null}
                      </div>

                      {(() => {
                        const safeWebUrl = isWeb ? toSafeHttpUrl(ev.source.url) : null
                        if (safeWebUrl) {
                          return (
                            <a
                              href={safeWebUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 text-[11px] font-medium text-[#C8754B] hover:underline"
                            >
                              <span>Mở liên kết</span>
                              <ExternalLink className="h-3 w-3" />
                            </a>
                          )
                        }
                        if (!isWeb && ev.citation.documentId && ev.source.exists) {
                          return (
                            <button
                              type="button"
                              onClick={() => {
                                const href = buildSourceViewerHref(ev.citation)
                                if (href) navigate(href)
                              }}
                              className="inline-flex items-center gap-1 text-[11px] font-medium text-[#786F68] hover:text-[#C8754B]"
                            >
                              <span>Mở tệp</span>
                              <ExternalLink className="h-3 w-3" />
                            </button>
                          )
                        }
                        return null
                      })()}
                    </div>
                  </article>
                )
              })}
            </div>
          )
        ) : (
          /* Tab Ghi chú Studio (NotebookLM Studio Notes) */
          <div className="space-y-2.5">
            {notes.length === 0 ? (
              <div className="py-8">
                <EmptyState
                  compact
                  icon={<NotebookPen className="h-5 w-5 text-[#C8754B]" />}
                  title="Chưa có ghi chú đã lưu"
                  description="Bấm 'Lưu ghi chú' ngay dưới mỗi câu trả lời AI để ghim các tổng hợp, công thức và lập luận quan trọng vào Studio tại đây."
                />
              </div>
            ) : (
              notes.map((note) => (
                <article
                  key={note.id}
                  className="rounded-xl border border-[#EAE2D9] bg-white p-3 shadow-2xs"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <h4 className="truncate text-[12.5px] font-semibold text-[#231F1D]">
                        {note.title}
                      </h4>
                      <span className="text-[10.5px] text-[#786F68]">
                        {formatDate(note.updatedAt)}
                      </span>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        type="button"
                        onClick={() => void handleCopyText(`note-${note.id}`, note.content)}
                        title="Sao chép ghi chú"
                        className="inline-flex h-6 w-6 items-center justify-center rounded text-[#786F68] hover:bg-[#F5F0EA] hover:text-[#231F1D]"
                      >
                        {copiedKey === `note-${note.id}` ? (
                          <Check className="h-3 w-3 text-[#C8754B]" />
                        ) : (
                          <Copy className="h-3 w-3" />
                        )}
                      </button>
                      <ExportFormatMenu
                        title={note.title}
                        content={note.content}
                        label=""
                        size="sm"
                        variant="ghost"
                      />
                      {onDeleteNote ? (
                        <button
                          type="button"
                          onClick={() => onDeleteNote(note.id)}
                          title="Xóa ghi chú"
                          className="inline-flex h-6 w-6 items-center justify-center rounded text-[#786F68] hover:bg-rose-50 hover:text-rose-600"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      ) : null}
                    </div>
                  </div>
                  <div className="markdown-body mt-2 max-h-44 overflow-y-auto border-t border-[#EAE2D9]/70 pt-2 text-[12px] leading-relaxed text-[#231F1D]">
                    <Markdown remarkPlugins={[remarkGfm]}>{note.content}</Markdown>
                  </div>
                </article>
              ))
            )}
          </div>
        )}
      </div>

      {/* Modal In-Place Context Reader (Đọc nguyên trang/đoạn lân cận mà không rời Chat) */}
      {contextEvidence ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <button
            type="button"
            tabIndex={-1}
            aria-label="Đóng khung đọc ngữ cảnh"
            onClick={closeInPlaceReader}
            className="absolute inset-0 bg-[#231F1D]/40 backdrop-blur-[1px]"
          />
          <div
            ref={readerDialogRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="in-place-reader-title"
            tabIndex={-1}
            className="relative z-10 flex max-h-[85vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-[#EAE2D9] bg-white shadow-2xl focus:outline-none"
          >
            <div className="flex items-center justify-between border-b border-[#EAE2D9] bg-[#F5F0EA] px-4 py-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#C8754B] text-[11px] font-bold text-white">
                    {contextEvidence.citation.refId}
                  </span>
                  <h3 id="in-place-reader-title" className="truncate text-sm font-semibold text-[#231F1D]">
                    {contextEvidence.source.title}
                  </h3>
                </div>
                <p className="mt-0.5 text-xs text-[#786F68]">
                  {contextEvidence.pageLabel || "Toàn tài liệu"}
                  {contextEvidence.citation.chunkIndex != null
                    ? ` · Đang tô sáng Đoạn #${contextEvidence.citation.chunkIndex}`
                    : ""}
                </p>
              </div>
              <div className="flex items-center gap-1.5">
                {contextEvidence.citation.documentId && contextEvidence.source.exists ? (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const url = buildSourceViewerHref(contextEvidence.citation)
                      closeInPlaceReader()
                      if (url) navigate(url)
                    }}
                  >
                    <ExternalLink className="mr-1 h-3.5 w-3.5" />
                    Mở trang tài liệu
                  </Button>
                ) : null}
                <button
                  type="button"
                  onClick={closeInPlaceReader}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-[#786F68] hover:bg-white hover:text-[#231F1D]"
                  aria-label="Đóng khung đọc ngữ cảnh"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
              {contextLoading ? (
                <div className="flex items-center justify-center gap-2 py-12 text-xs text-[#786F68]">
                  <Loader2 className="h-4 w-4 animate-spin text-[#C8754B]" />
                  <span>Đang tải nguyên văn trang gốc từ tài liệu...</span>
                </div>
              ) : contextChunks.length === 0 ? (
                <div className="rounded-xl border border-[#EAE2D9] bg-[#FDF7F3] p-4">
                  <div className="markdown-body text-[13.5px] leading-relaxed">
                    <Markdown remarkPlugins={[remarkGfm]}>
                      {contextEvidence.fullText || contextEvidence.snippet}
                    </Markdown>
                  </div>
                </div>
              ) : (
                <WindowedChunkFeed
                  items={contextChunks}
                  itemKey={(chunk) => chunk.id}
                  initialWindow={20}
                  step={20}
                  className="space-y-3"
                  resetKey={`${contextEvidence.citation.documentId ?? ""}:${contextEvidence.citation.chunkIndex ?? ""}`}
                  anchorIndex={
                    contextEvidence.citation.chunkIndex != null
                      ? contextChunks.findIndex(
                          (chunk) => chunk.chunk_index === contextEvidence.citation.chunkIndex,
                        )
                      : null
                  }
                  renderItem={(chunk) => {
                    const isTarget =
                      contextEvidence.citation.chunkIndex != null &&
                      chunk.chunk_index === contextEvidence.citation.chunkIndex
                    return (
                      <div
                        className={cn(
                          "rounded-xl border p-3.5 transition-all",
                          isTarget
                            ? "border-[#C8754B] bg-[#F9EBE2]/75 ring-2 ring-[#C8754B]/25"
                            : "border-[#EAE2D9] bg-white",
                        )}
                      >
                        <div className="mb-1.5 flex items-center justify-between text-[11px] text-[#786F68]">
                          <span className="font-semibold text-[#231F1D]">
                            Đoạn #{chunk.chunk_index} · Trang {chunk.page_number}
                          </span>
                          {isTarget ? (
                            <span className="rounded bg-[#C8754B] px-2 py-0.5 text-[10px] font-semibold text-white">
                              Trích dẫn đang xem
                            </span>
                          ) : null}
                        </div>
                        <div className="markdown-body text-[13.5px] leading-relaxed text-[#231F1D]">
                          {isTarget ? (
                            renderHighlightedChunk(chunk.content, contextEvidence.snippet)
                          ) : (
                            <Markdown remarkPlugins={[remarkGfm]}>{chunk.content}</Markdown>
                          )}
                        </div>
                      </div>
                    )
                  }}
                />
              )}
            </div>
          </div>
        </div>
      ) : null}
    </aside>
  )
}
