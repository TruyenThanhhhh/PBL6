import { memo } from "react"
import {
  ArrowUpRight,
  BookOpen,
  Brain,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  Clock,
  Copy,
  FileText,
  GraduationCap,
  Layers,
  Network,
  RefreshCw,
  Sparkles,
  StickyNote,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react"
import {
  Alert,
  Button,
  DropdownMenu,
  DropdownMenuItem,
  DropdownMenuLabel,
  Tooltip,
} from "@/components/ui"
import { CitationMarkdown } from "@/features/citations/CitationMarkdown"
import type { ChatMessage, KnowledgeDocument, Notebook } from "@/types"
import { cn } from "@/utils/cn"
import { formatDate } from "@/utils/format"
import { parseMessageSuggestions, type StudyFromMessageKind } from "./chat-utils"
import { ChatMessageActionCards } from "./ChatMessageActionCards"

export interface ChatMessageItemProps {
  message: ChatMessage
  documents: KnowledgeDocument[]
  notebooks: Notebook[]
  busy: boolean
  isCopied: boolean
  isPinned: boolean
  vote: "up" | "down" | undefined
  onSelectCitation: (refId: number) => void
  onRetry: (msgId: string) => void
  onAskSuggestion: (suggestion: string) => void
  onPinToNote: (msg: ChatMessage) => void
  onCopy: (msg: ChatMessage) => void
  onFeedback: (msgId: string, vote: "up" | "down") => void
  onCreateStudy: (msg: ChatMessage, kind: StudyFromMessageKind) => void
  onOpenStudyTab: (studyTab: string) => void
  onSaveComposedNote: (title: string, content: string) => void
}

export const ChatMessageItem = memo(function ChatMessageItem({
  message,
  documents,
  notebooks,
  busy,
  isCopied,
  isPinned,
  vote,
  onSelectCitation,
  onRetry,
  onAskSuggestion,
  onPinToNote,
  onCopy,
  onFeedback,
  onCreateStudy,
  onOpenStudyTab,
  onSaveComposedNote,
}: ChatMessageItemProps) {
  const isUser = message.role === "user"
  const { mainContent, suggestions } = isUser
    ? { mainContent: message.content, suggestions: [] }
    : parseMessageSuggestions(message.content)
  const attachedDocsForMsg = documents.filter((d) =>
    message.attachedDocumentIds?.includes(d.id),
  )
  const scopeNb = notebooks.find((n) => n.id === message.notebookScopeId)
  const reasoningSteps = message.actionArtifact?.reasoning_steps ?? message.reasoningSteps ?? []

  return (
    <article
      className={
        isUser
          ? "ml-auto max-w-[80%] rounded-xl bg-[#F1F6F5] border border-[#DCE7E4] px-3.5 py-2.5 text-[#172B29]"
          : "border-b border-[#DCE7E4]/80 pb-5 last:border-b-0"
      }
    >
      {!isUser ? (
        <div className="mb-2 flex items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-1.5">
            <span className="flex h-4.5 w-4.5 items-center justify-center rounded bg-[#087F73] text-[9.5px] font-bold text-white">
              M
            </span>
            <span className="font-semibold text-[#172B29] text-xs">Motivo AI</span>
          </div>
          <span className="text-[10.5px] text-[#647C79]">{formatDate(message.createdAt)}</span>
        </div>
      ) : null}

      {isUser && (attachedDocsForMsg.length > 0 || scopeNb) ? (
        <div className="mb-1 flex flex-wrap items-center gap-1">
          {scopeNb ? (
            <span className="inline-flex items-center gap-1 rounded border border-[#DCE7E4] bg-white px-1.5 py-0.2 text-[10.5px] text-[#172B29]">
              <BookOpen className="h-2.5 w-2.5 text-[#087F73]" />
              {scopeNb.name}
            </span>
          ) : null}
          {attachedDocsForMsg.map((d) => (
            <span
              key={d.id}
              className="inline-flex items-center gap-1 rounded border border-[#DCE7E4] bg-white px-1.5 py-0.2 text-[10.5px] text-[#172B29]"
            >
              <FileText className="h-2.5 w-2.5 text-[#087F73]" />
              {d.fileName}
            </span>
          ))}
        </div>
      ) : null}

      {isUser ? (
        <div className="space-y-1.5">
          {message.imageDataUrl ? (
            <img
              src={message.imageDataUrl}
              alt="Ảnh đính kèm"
              className="max-h-56 w-auto rounded-lg border border-[#DCE7E4] bg-white object-contain"
            />
          ) : null}
          <p className="whitespace-pre-wrap text-[13.5px] leading-relaxed text-[#172B29]">
            {message.content}
          </p>
        </div>
      ) : message.error ? (
        <div className="space-y-2.5">
          <Alert tone="error" title="Không thể tạo câu trả lời" description={message.error} />
          <Button
            variant="outline"
            size="sm"
            leftIcon={<RefreshCw className="h-3 w-3" />}
            disabled={busy}
            onClick={() => onRetry(message.id)}
          >
            Thử lại
          </Button>
        </div>
      ) : message.streaming && !message.content ? (
        <div className="space-y-2 py-1.5" aria-live="polite">
          <div className="flex items-center gap-2 text-xs text-[#647C79]">
            <span className="h-1.5 w-1.5 animate-ping rounded-full bg-[#087F73]" />
            <span>{message.progressLabel || "Đang tìm thông tin trong tài liệu..."}</span>
          </div>
          {message.reasoningSteps && message.reasoningSteps.length > 0 ? (
            <div className="space-y-1 rounded-lg border border-[#DCE7E4] bg-[#F1F6F5]/70 px-3 py-2 text-[11px] text-[#172B29]">
              {message.reasoningSteps.map((st) => (
                <div key={st.step} className="flex items-start gap-1.5">
                  <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-[#087F73]" />
                  <span>
                    <strong>Bước {st.step} ({st.title}):</strong> {st.detail}
                  </span>
                </div>
              ))}
            </div>
          ) : null}
          {message.citations.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5">
              {message.citations.slice(0, 4).map((c) => (
                <button
                  key={c.refId}
                  type="button"
                  onClick={() => onSelectCitation(c.refId)}
                  className="inline-flex items-center gap-1 rounded-full border border-[#DCE7E4] bg-[#F1F6F5] px-2 py-0.5 text-[11px] text-[#172B29] hover:border-[#087F73] hover:text-[#087F73]"
                >
                  <span className="font-semibold text-[#087F73]">[{c.refId}]</span>
                  <span className="max-w-[160px] truncate">{c.documentName}</span>
                </button>
              ))}
            </div>
          ) : (
            <div className="h-2.5 w-1/2 animate-pulse rounded bg-[#F1F6F5]" />
          )}
        </div>
      ) : (
        <div className="space-y-3 text-[#172B29]">
          {reasoningSteps.length > 0 ? (
            <details className="rounded-lg border border-[#DCE7E4] bg-[#F1F6F5]/60 px-3 py-2 text-xs">
              <summary className="flex cursor-pointer items-center justify-between font-medium text-[#087F73] select-none">
                <span className="flex items-center gap-1.5">
                  <Brain className="h-3.5 w-3.5" />
                  <span>Quá trình AI tự suy luận ({reasoningSteps.length} bước)</span>
                  {message.actionArtifact?.sandbox?.ok ? (
                    <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
                      Đã kiểm chứng Python Sandbox
                    </span>
                  ) : null}
                </span>
                <ChevronDown className="h-3.5 w-3.5 text-[#647C79]" />
              </summary>
              <div className="mt-2 space-y-1.5 border-t border-[#DCE7E4]/70 pt-2 text-[11.5px] text-[#172B29]">
                {reasoningSteps.map((st) => (
                  <div key={st.step} className="flex items-start gap-1.5">
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#087F73]" />
                    <div>
                      <span className="font-semibold">
                        Bước {st.step} — {st.title}:
                      </span>{" "}
                      {st.detail}
                    </div>
                  </div>
                ))}
                {message.actionArtifact?.sandbox?.ok ? (
                  <div className="mt-1.5 rounded border border-emerald-200 bg-white px-2.5 py-1.5 font-mono text-[11px]">
                    <div className="font-sans text-[10.5px] font-semibold text-emerald-700">
                      Chi tiết kiểm chứng tính toán / điều kiện:
                    </div>
                    {message.actionArtifact.sandbox.steps.map((sb, sIdx) => (
                      <div key={sIdx}>
                        {sb.expr} → <strong>{String(sb.value)}</strong>
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            </details>
          ) : null}

          <CitationMarkdown
            content={mainContent}
            citationCount={message.citations?.length ?? 0}
          />

          {message.actionArtifact && !message.streaming ? (
            <ChatMessageActionCards
              artifact={message.actionArtifact}
              fallbackMarkdown={mainContent}
              onOpenStudyTab={onOpenStudyTab}
              onSaveComposedNote={onSaveComposedNote}
            />
          ) : null}
        </div>
      )}

      {!isUser && suggestions.length > 0 && !message.streaming ? (
        <div className="mt-3.5 space-y-2 border-t border-[#DCE7E4]/70 pt-3">
          <div className="flex items-center gap-1.5 text-xs font-medium text-[#087F73]">
            <Sparkles className="h-3.5 w-3.5" />
            <span>Gợi ý tìm hiểu tiếp:</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {suggestions.map((sug, sIdx) => (
              <button
                key={sIdx}
                type="button"
                disabled={busy}
                onClick={() => onAskSuggestion(sug)}
                className="group inline-flex items-center gap-1.5 rounded-full border border-[#DCE7E4] bg-white px-3 py-1.5 text-left text-xs text-[#172B29] shadow-xs transition hover:border-[#087F73] hover:bg-[#F1F6F5] hover:text-[#087F73] disabled:opacity-50"
              >
                <span>{sug}</span>
                <ArrowUpRight className="h-3 w-3 text-[#647C79] transition group-hover:text-[#087F73]" />
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {!isUser && !message.streaming && !message.error ? (
        <div className="mt-3 pt-1">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1">
              <button
                type="button"
                onClick={() => onPinToNote(message)}
                className={cn(
                  "inline-flex h-6.5 items-center gap-1 rounded border px-2 text-xs font-medium transition-colors",
                  isPinned
                    ? "border-[#087F73]/40 bg-[#E8F4F2] text-[#087F73]"
                    : "border-[#DCE7E4] bg-white text-[#172B29] hover:border-[#087F73] hover:text-[#087F73]",
                )}
              >
                {isPinned ? (
                  <Check className="h-3 w-3" />
                ) : (
                  <StickyNote className="h-3 w-3 text-[#087F73]" />
                )}
                <span className="text-[11px]">
                  {isPinned ? "Đã lưu Studio" : "Lưu ghi chú"}
                </span>
              </button>

              <button
                type="button"
                onClick={() => onCopy(message)}
                className="inline-flex h-6.5 items-center gap-1 rounded px-1.5 text-xs text-[#647C79] transition-colors hover:bg-[#F1F6F5] hover:text-[#172B29]"
              >
                {isCopied ? (
                  <Check className="h-3 w-3 text-[#087F73]" />
                ) : (
                  <Copy className="h-3 w-3" />
                )}
                <span className="text-[11px]">
                  {isCopied ? "Đã chép" : "Copy"}
                </span>
              </button>

              <button
                type="button"
                disabled={busy}
                onClick={() => onRetry(message.id)}
                className="inline-flex h-6.5 items-center gap-1 rounded px-1.5 text-xs text-[#647C79] transition-colors hover:bg-[#F1F6F5] hover:text-[#172B29] disabled:opacity-40"
              >
                <RefreshCw className="h-3 w-3" />
                <span className="text-[11px]">Tạo lại</span>
              </button>

              <div className="mx-1 h-3 w-px bg-[#DCE7E4]" />

              <Tooltip content="Hữu ích" side="bottom">
                <button
                  type="button"
                  onClick={() => onFeedback(message.id, "up")}
                  aria-label="Hữu ích"
                  className={cn(
                    "inline-flex h-6.5 w-6.5 items-center justify-center rounded transition-colors",
                    vote === "up"
                      ? "text-[#087F73]"
                      : "text-[#647C79] hover:bg-[#F1F6F5] hover:text-[#172B29]",
                  )}
                >
                  <ThumbsUp className="h-3 w-3" />
                </button>
              </Tooltip>

              <Tooltip content="Chưa chính xác" side="bottom">
                <button
                  type="button"
                  onClick={() => onFeedback(message.id, "down")}
                  aria-label="Chưa chính xác"
                  className={cn(
                    "inline-flex h-6.5 w-6.5 items-center justify-center rounded transition-colors",
                    vote === "down"
                      ? "text-rose-600"
                      : "text-[#647C79] hover:bg-[#F1F6F5] hover:text-[#172B29]",
                  )}
                >
                  <ThumbsDown className="h-3 w-3" />
                </button>
              </Tooltip>

              {message.modelId || message.latencySeconds != null ? (
                <span className="ml-1 hidden items-center gap-1 rounded-md bg-[#F1F6F5] px-2 py-0.5 text-[10.5px] text-[#647C79] sm:inline-flex">
                  <Clock className="h-2.5 w-2.5" />
                  <span>
                    {[
                      message.modelId && message.modelId !== "auto" ? message.modelId : null,
                      message.latencySeconds != null
                        ? `${message.latencySeconds.toFixed(1)}s`
                        : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </span>
              ) : null}
            </div>

            <DropdownMenu
              align="end"
              trigger={
                <button
                  type="button"
                  className="inline-flex h-6.5 items-center gap-1 rounded border border-[#DCE7E4] bg-white px-2 text-[11px] font-medium text-[#172B29] transition-colors hover:border-[#087F73] hover:text-[#087F73]"
                >
                  <GraduationCap className="h-3 w-3 text-[#087F73]" />
                  <span>Tạo học liệu</span>
                </button>
              }
            >
              <DropdownMenuLabel>Tạo học liệu từ câu trả lời</DropdownMenuLabel>
              <DropdownMenuItem
                icon={<FileText className="h-3.5 w-3.5" />}
                onClick={() => onCreateStudy(message, "summary")}
              >
                Lưu Tóm tắt / Ghi chú
              </DropdownMenuItem>
              <DropdownMenuItem
                icon={<Sparkles className="h-3.5 w-3.5" />}
                onClick={() => onCreateStudy(message, "quiz")}
              >
                Tạo Quiz trắc nghiệm
              </DropdownMenuItem>
              <DropdownMenuItem
                icon={<Layers className="h-3.5 w-3.5" />}
                onClick={() => onCreateStudy(message, "flashcards")}
              >
                Tạo thẻ nhớ Flashcards
              </DropdownMenuItem>
              <DropdownMenuItem
                icon={<Network className="h-3.5 w-3.5" />}
                onClick={() => onCreateStudy(message, "mindmap")}
              >
                Tạo Sơ đồ tư duy (Mindmap)
              </DropdownMenuItem>
              <DropdownMenuItem
                icon={<Calendar className="h-3.5 w-3.5" />}
                onClick={() => onCreateStudy(message, "plan")}
              >
                Tạo Lộ trình học tập (Plan)
              </DropdownMenuItem>
            </DropdownMenu>
          </div>
        </div>
      ) : null}
    </article>
  )
})
