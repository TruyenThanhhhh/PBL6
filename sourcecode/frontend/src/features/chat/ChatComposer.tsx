import { useRef, useState, type ClipboardEvent } from "react"
import {
  ArrowUp,
  BookOpen,
  Brain,
  Check,
  ChevronDown,
  Cpu,
  FileText,
  ImagePlus,
  Loader2,
  Paperclip,
  Square,
  X,
  Zap,
} from "lucide-react"
import {
  Button,
  DropdownMenu,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  Tooltip,
} from "@/components/ui"
import type {
  AIMode,
  ChatImageAttachment,
  KnowledgeDocument,
  Notebook,
  ReasoningMode,
  Workspace,
} from "@/types"
import { AI_MODEL_OPTIONS, getModeDescriptor } from "@/services/chat-service"
import { formatBytes } from "@/utils/format"
import { prepareChatImageAttachment } from "@/utils/image-upload"
import { cn } from "@/utils/cn"

export function ChatComposer({
  value,
  onChange,
  onSend,
  onCancel,
  busy,
  aiMode = "auto",
  onModeChange,
  reasoningMode = "auto",
  onReasoningModeChange,
  modelId,
  onModelChange,
  notebooks,
  selectedNotebookId,
  onSelectNotebook,
  workspaceDocuments,
  attachedDocIds,
  onToggleAttachDoc,
  onClearAttachedDocs,
  attachedImage,
  onAttachImage,
  visionAvailable,
}: {
  value: string
  onChange: (next: string) => void
  onSend: () => void
  onCancel: () => void
  busy: boolean
  aiMode?: AIMode
  onModeChange?: (mode: AIMode) => void
  reasoningMode?: ReasoningMode
  onReasoningModeChange?: (mode: ReasoningMode) => void
  modelId: string
  onModelChange: (modelId: string) => void
  currentWorkspace?: Workspace
  notebooks: Notebook[]
  selectedNotebookId: string | null
  onSelectNotebook: (notebookId: string | null) => void
  workspaceDocuments: KnowledgeDocument[]
  attachedDocIds: string[]
  onToggleAttachDoc: (docId: string) => void
  onClearAttachedDocs: () => void
  attachedImage?: ChatImageAttachment | null
  onAttachImage?: (img: ChatImageAttachment | null) => void
  visionAvailable?: boolean
  backendOnline?: boolean
}) {
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const imageInputRef = useRef<HTMLInputElement>(null)
  const [imageError, setImageError] = useState<string | null>(null)
  const [processingImage, setProcessingImage] = useState(false)
  const attachedDocs = workspaceDocuments.filter((d) => attachedDocIds.includes(d.id))
  const currentModelOption =
    AI_MODEL_OPTIONS.find((m) => m.id === modelId) ?? AI_MODEL_OPTIONS[0]

  const handleSelectImageFile = async (file: File | null | undefined) => {
    if (!file || !onAttachImage) return
    setImageError(null)
    setProcessingImage(true)
    try {
      const prepared = await prepareChatImageAttachment(file)
      onAttachImage(prepared)
    } catch (err) {
      setImageError(err instanceof Error ? err.message : "Không thể xử lý ảnh đính kèm.")
    } finally {
      setProcessingImage(false)
    }
  }

  const handlePaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    if (!onAttachImage) return
    const items = Array.from(e.clipboardData?.items ?? [])
    const imgItem = items.find((item) => item.type.startsWith("image/"))
    if (imgItem) {
      const file = imgItem.getAsFile()
      if (file) {
        e.preventDefault()
        void handleSelectImageFile(file)
      }
    }
  }

  const adjustHeight = (el: HTMLTextAreaElement) => {
    el.style.height = "auto"
    const nextHeight = Math.min(Math.max(el.scrollHeight, 40), 160)
    el.style.height = `${nextHeight}px`
  }

  const handleTextChange = (next: string) => {
    onChange(next)
    if (textareaRef.current) {
      adjustHeight(textareaRef.current)
    }
  }

  const canSend = Boolean(value.trim() || attachedImage) && !busy && !processingImage

  const handleTriggerSend = () => {
    if (!canSend) return
    onSend()
    if (textareaRef.current) {
      textareaRef.current.style.height = "40px"
    }
  }

  const scopeLabel =
    attachedDocs.length === 0
      ? `Tất cả tài liệu (${workspaceDocuments.length})`
      : attachedDocs.length === 1
        ? attachedDocs[0].fileName
        : `${attachedDocs.length}/${workspaceDocuments.length} tài liệu đã chọn`

  return (
    <div className="border-t border-[#EAE2D9]/80 bg-[#FAF8F5] px-4 pt-2 pb-4 md:px-8">
      <div className="mx-auto max-w-3xl">
        {/* Khung nhập liệu phong cách Pebble ấm áp */}
        <div className="overflow-hidden rounded-[22px] border border-[#E5DBD0] bg-white shadow-[0_8px_24px_-12px_rgba(35,31,29,0.1)] transition-all focus-within:border-[#C8754B] focus-within:ring-3 focus-within:ring-[#C8754B]/14">
          {/* Chip tài liệu đính kèm (chỉ hiển thị khi có đính kèm) */}
          {attachedDocs.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5 border-b border-[#EAE2D9] bg-[#F5F0EA] px-3 py-1.5 text-xs">
              {attachedDocs.map((doc) => (
                <span
                  key={doc.id}
                  className="inline-flex items-center gap-1 rounded border border-[#EAE2D9] bg-white px-2 py-0.5 text-[11px] font-medium text-[#231F1D]"
                >
                  <FileText className="h-3 w-3 text-[#C8754B]" />
                  <span className="max-w-[150px] truncate">{doc.fileName}</span>
                  <button
                    type="button"
                    onClick={() => onToggleAttachDoc(doc.id)}
                    className="ml-0.5 text-[#786F68] hover:text-[#231F1D]"
                    aria-label={`Bỏ đính kèm ${doc.fileName}`}
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
              {attachedDocs.length > 1 ? (
                <button
                  type="button"
                  onClick={onClearAttachedDocs}
                  className="text-[11px] text-[#786F68] underline hover:text-[#231F1D]"
                >
                  Xóa hết
                </button>
              ) : null}
            </div>
          ) : null}

          {/* Preview ảnh đính kèm / lỗi xử lý ảnh */}
          {attachedImage || imageError ? (
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EAE2D9] bg-[#F5F0EA] px-3 py-2 text-xs">
              {attachedImage ? (
                <div className="flex items-center gap-2.5 min-w-0">
                  <img
                    src={attachedImage.dataUrl}
                    alt={attachedImage.name}
                    className="h-11 w-11 shrink-0 rounded-md border border-[#EAE2D9] object-cover bg-white"
                  />
                  <div className="min-w-0">
                    <p className="truncate text-[11.5px] font-medium text-[#231F1D]">
                      {attachedImage.name}
                    </p>
                    <p className="text-[10.5px] text-[#786F68]">
                      {formatBytes(attachedImage.sizeBytes)} ·{" "}
                      {visionAvailable === false
                        ? "Cần cài model Vision (vd: ollama pull qwen3-vl:2b-instruct)"
                        : "Sẵn sàng phân tích bằng Vision AI"}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      onAttachImage?.(null)
                      setImageError(null)
                    }}
                    className="ml-1 inline-flex h-5 w-5 items-center justify-center rounded-full border border-[#EAE2D9] bg-white text-[#786F68] hover:text-[#231F1D]"
                    aria-label="Xóa ảnh đính kèm"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </div>
              ) : null}
              {imageError ? (
                <span className="text-[11px] text-red-600">{imageError}</span>
              ) : null}
            </div>
          ) : null}

          {/* Ô nhập Textarea tự giãn chiều cao */}
          <div className="px-3.5 pt-2.5 pb-1">
            <textarea
              ref={textareaRef}
              value={value}
              onChange={(e) => handleTextChange(e.target.value)}
              onPaste={handlePaste}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault()
                  handleTriggerSend()
                }
              }}
              rows={1}
              placeholder={
                attachedImage
                  ? "Nhập câu hỏi về hình ảnh này... (Enter để gửi)"
                  : "Đặt câu hỏi từ tài liệu hoặc dán ảnh (Ctrl+V)... (Enter để gửi)"
              }
              className="max-h-[160px] min-h-[40px] w-full resize-none border-0 bg-transparent py-1 text-sm leading-relaxed text-[#231F1D] placeholder:text-[#786F68] focus:outline-none focus-visible:outline-none"
            />
          </div>

          {/* Thanh công cụ dưới: Scope, Attach, Model & Send Button */}
          <div className="flex items-center justify-between gap-2 px-2.5 pb-2 pt-0.5">
            <div className="flex flex-wrap items-center gap-1">
              {/* Chọn nguồn tài liệu truy xuất (Kiểu NotebookLM: chọn tất cả hoặc từng tài liệu cụ thể) */}
              <DropdownMenu
                align="start"
                side="top"
                trigger={
                  <button
                    type="button"
                    className={cn(
                      "inline-flex h-6.5 items-center gap-1 rounded-md border px-2 text-[11px] font-medium transition-colors",
                      attachedDocs.length > 0
                        ? "border-[#C8754B] bg-[#C8754B]/10 text-[#C8754B]"
                        : "border-[#EAE2D9] bg-[#F5F0EA] text-[#231F1D] hover:border-[#C8754B]",
                    )}
                    aria-label="Chọn nguồn tài liệu"
                  >
                    <FileText className="h-3 w-3 text-[#C8754B]" />
                    <span className="max-w-[200px] truncate">{scopeLabel}</span>
                    <ChevronDown className="h-2.5 w-2.5 text-[#786F68]" />
                  </button>
                }
              >
                <DropdownMenuLabel>Phạm vi tài liệu ({workspaceDocuments.length})</DropdownMenuLabel>
                <DropdownMenuItem
                  icon={
                    <Check
                      className={cn(
                        "h-3.5 w-3.5",
                        attachedDocs.length === 0 ? "text-[#C8754B]" : "opacity-0",
                      )}
                    />
                  }
                  onClick={() => {
                    onSelectNotebook(null)
                    onClearAttachedDocs()
                  }}
                >
                  <span className={cn(attachedDocs.length === 0 && "font-semibold text-[#C8754B]")}>
                    Tất cả tài liệu ({workspaceDocuments.length})
                  </span>
                </DropdownMenuItem>

                <DropdownMenuSeparator />
                <DropdownMenuLabel>Tài liệu trong không gian</DropdownMenuLabel>
                {workspaceDocuments.length === 0 ? (
                  <div className="px-3 py-2 text-xs text-[#786F68]">
                    Chưa có tài liệu nào trong không gian này.
                  </div>
                ) : (
                  workspaceDocuments.map((doc) => {
                    const isAttached = attachedDocIds.includes(doc.id)
                    return (
                      <DropdownMenuItem
                        key={doc.id}
                        icon={
                          <span
                            className={cn(
                              "flex h-3.5 w-3.5 items-center justify-center rounded border",
                              isAttached
                                ? "border-[#C8754B] bg-[#C8754B] text-white"
                                : "border-[#EAE2D9]",
                            )}
                          >
                            {isAttached ? <Check className="h-2.5 w-2.5 stroke-[3]" /> : null}
                          </span>
                        }
                        onClick={() => onToggleAttachDoc(doc.id)}
                        className="flex items-center justify-between gap-3"
                      >
                        <span
                          className={cn(
                            "truncate text-xs",
                            isAttached && "font-semibold text-[#C8754B]",
                          )}
                        >
                          {doc.fileName}
                        </span>
                        <span className="shrink-0 text-[10.5px] text-[#786F68]">
                          {formatBytes(doc.fileSize)}
                        </span>
                      </DropdownMenuItem>
                    )
                  })
                )}

                {notebooks.length > 0 ? (
                  <>
                    <DropdownMenuSeparator />
                    <DropdownMenuLabel>Phân loại Notebook</DropdownMenuLabel>
                    {notebooks.map((nb) => (
                      <DropdownMenuItem
                        key={nb.id}
                        icon={<BookOpen className="h-3.5 w-3.5 text-[#786F68]" />}
                        shortcut={selectedNotebookId === nb.id ? "Đang chọn" : undefined}
                        onClick={() => onSelectNotebook(nb.id)}
                      >
                        {nb.name}
                      </DropdownMenuItem>
                    ))}
                  </>
                ) : null}
              </DropdownMenu>

              {/* Đính kèm tài liệu */}
              <DropdownMenu
                align="start"
                side="top"
                trigger={
                  <button
                    type="button"
                    aria-label="Đính kèm tài liệu"
                    title="Đính kèm tài liệu"
                    className={cn(
                      "inline-flex h-6.5 items-center gap-1 rounded-md px-1.5 text-xs transition-colors",
                      attachedDocIds.length > 0
                        ? "bg-[#C8754B]/10 font-semibold text-[#C8754B]"
                        : "text-[#786F68] hover:bg-[#F5F0EA] hover:text-[#231F1D]",
                    )}
                  >
                    <Paperclip className="h-3.5 w-3.5" />
                    {attachedDocIds.length > 0 ? (
                      <span className="text-[10px]">{attachedDocIds.length}</span>
                    ) : null}
                  </button>
                }
              >
                <DropdownMenuLabel>Đính kèm tài liệu ({workspaceDocuments.length})</DropdownMenuLabel>
                {workspaceDocuments.length === 0 ? (
                  <div className="px-2.5 py-2 text-xs text-[#786F68]">
                    Chưa có tài liệu trong không gian này.
                  </div>
                ) : (
                  workspaceDocuments.map((doc) => {
                    const isAttached = attachedDocIds.includes(doc.id)
                    return (
                      <DropdownMenuItem
                        key={doc.id}
                        icon={
                          <span
                            className={cn(
                              "flex h-3.5 w-3.5 items-center justify-center rounded border",
                              isAttached
                                ? "border-[#C8754B] bg-[#C8754B] text-white"
                                : "border-[#EAE2D9]",
                            )}
                          >
                            {isAttached ? <Check className="h-2.5 w-2.5 stroke-[3]" /> : null}
                          </span>
                        }
                        onClick={() => onToggleAttachDoc(doc.id)}
                        className="flex items-center justify-between gap-3"
                      >
                        <span
                          className={cn(
                            "truncate text-xs",
                            isAttached && "font-semibold text-[#C8754B]",
                          )}
                        >
                          {doc.fileName}
                        </span>
                        <span className="shrink-0 text-[10.5px] text-[#786F68]">
                          {formatBytes(doc.fileSize)}
                        </span>
                      </DropdownMenuItem>
                    )
                  })
                )}
              </DropdownMenu>

              {onAttachImage ? (
                <>
                  <input
                    ref={imageInputRef}
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    className="hidden"
                    onChange={(e) => {
                      const file = e.target.files?.[0]
                      void handleSelectImageFile(file)
                      e.target.value = ""
                    }}
                  />
                  <Tooltip content="Đính kèm hoặc dán ảnh (Ctrl+V)" side="top">
                    <button
                      type="button"
                      disabled={processingImage || busy}
                      onClick={() => imageInputRef.current?.click()}
                      aria-label="Đính kèm ảnh"
                      className={cn(
                        "inline-flex h-6.5 items-center gap-1 rounded-md px-1.5 text-xs transition-colors",
                        attachedImage
                          ? "bg-[#C8754B]/10 font-semibold text-[#C8754B]"
                          : "text-[#786F68] hover:bg-[#F5F0EA] hover:text-[#231F1D]",
                      )}
                    >
                      {processingImage ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <ImagePlus className="h-3.5 w-3.5" />
                      )}
                    </button>
                  </Tooltip>
                </>
              ) : null}

              {/* Chọn mô hình LLM */}
              <DropdownMenu
                align="start"
                side="top"
                trigger={
                  <button
                    type="button"
                    aria-label="Chọn mô hình LLM"
                    title={`Mô hình: ${currentModelOption?.label ?? modelId}`}
                    className="inline-flex h-6.5 items-center gap-1 rounded-md px-1.5 text-xs text-[#786F68] transition-colors hover:bg-[#F5F0EA] hover:text-[#231F1D]"
                  >
                    <Cpu className="h-3.5 w-3.5" />
                    <span className="hidden font-mono text-[10.5px] sm:inline">
                      {currentModelOption?.label ?? modelId}
                    </span>
                  </button>
                }
              >
                <DropdownMenuLabel>Mô hình LLM</DropdownMenuLabel>
                {AI_MODEL_OPTIONS.map((m) => (
                  <DropdownMenuItem
                    key={m.id}
                    shortcut={modelId === m.id ? "Đang chọn" : undefined}
                    onClick={() => onModelChange(m.id)}
                  >
                    <div>
                      <div className="font-medium text-[#231F1D]">{m.label}</div>
                      <div className="text-[11px] text-[#786F68]">{m.description}</div>
                    </div>
                  </DropdownMenuItem>
                ))}
              </DropdownMenu>

              {onReasoningModeChange ? (
                <DropdownMenu
                  align="start"
                  side="top"
                  trigger={
                    <button
                      type="button"
                      aria-label="Chế độ suy luận"
                      title="Chọn mức độ suy luận của AI (Tự động / Nhanh / Suy luận sâu)"
                      className={cn(
                        "inline-flex h-6.5 items-center gap-1 rounded-md border px-2 text-[11px] font-medium transition-colors",
                        reasoningMode === "deep"
                          ? "border-[#C8754B] bg-[#C8754B]/10 text-[#C8754B]"
                          : reasoningMode === "fast"
                            ? "border-amber-300 bg-amber-50 text-amber-800"
                            : "border-[#EAE2D9] bg-[#F5F0EA] text-[#786F68] hover:border-[#C8754B] hover:text-[#231F1D]",
                      )}
                    >
                      {reasoningMode === "deep" ? (
                        <Brain className="h-3 w-3" />
                      ) : reasoningMode === "fast" ? (
                        <Zap className="h-3 w-3" />
                      ) : (
                        <Brain className="h-3 w-3 opacity-75" />
                      )}
                      <span className="hidden sm:inline">
                        {reasoningMode === "deep"
                          ? "Suy luận sâu"
                          : reasoningMode === "fast"
                            ? "Siêu nhanh"
                            : "Tự động"}
                      </span>
                    </button>
                  }
                >
                  <DropdownMenuLabel>Chế độ Suy luận AI</DropdownMenuLabel>
                  <DropdownMenuItem
                    shortcut={reasoningMode === "auto" ? "Đang chọn" : undefined}
                    onClick={() => onReasoningModeChange("auto")}
                  >
                    <div>
                      <div className="font-medium text-[#231F1D]">Tự động (Khuyên dùng)</div>
                      <div className="text-[11px] text-[#786F68]">
                        Hỏi thường trả lời nhanh; tự kích hoạt suy luận sâu khi gặp bài toán/tình huống phức tạp.
                      </div>
                    </div>
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    shortcut={reasoningMode === "fast" ? "Đang chọn" : undefined}
                    onClick={() => onReasoningModeChange("fast")}
                  >
                    <div>
                      <div className="font-medium text-[#231F1D]">Siêu nhanh (Tối ưu máy yếu)</div>
                      <div className="text-[11px] text-[#786F68]">
                        Chỉ chạy 1 lượt RAG gọn nhẹ để đạt tốc độ phản hồi nhanh nhất.
                      </div>
                    </div>
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    shortcut={reasoningMode === "deep" ? "Đang chọn" : undefined}
                    onClick={() => onReasoningModeChange("deep")}
                  >
                    <div>
                      <div className="font-medium text-[#231F1D]">Suy luận sâu (Đa bước + Sandbox)</div>
                      <div className="text-[11px] text-[#786F68]">
                        Tự phân tách vấn đề, truy xuất nhiều vòng, kiểm chứng Python Sandbox & đối chiếu chéo.
                      </div>
                    </div>
                  </DropdownMenuItem>
                </DropdownMenu>
              ) : null}

              {onModeChange ? (
                <DropdownMenu
                  align="start"
                  side="top"
                  trigger={
                    <button
                      type="button"
                      className="inline-flex h-6.5 items-center gap-1 rounded-md px-1.5 text-xs text-[#786F68] transition-colors hover:bg-[#F5F0EA] hover:text-[#231F1D] sm:hidden"
                    >
                      <span className="text-[10.5px]">{getModeDescriptor(aiMode).label}</span>
                    </button>
                  }
                >
                  <DropdownMenuLabel>Chế độ RAG</DropdownMenuLabel>
                  {(["auto", "local", "hybrid", "web"] as AIMode[]).map((m) => (
                    <DropdownMenuItem
                      key={m}
                      shortcut={aiMode === m ? "Đang chọn" : undefined}
                      onClick={() => onModeChange(m)}
                    >
                      {getModeDescriptor(m).label}
                    </DropdownMenuItem>
                  ))}
                </DropdownMenu>
              ) : null}
            </div>

            {/* Nút Gửi CTA Primary #C8754B */}
            <div className="flex items-center gap-2">
              {busy ? (
                <div className="flex items-center gap-1.5">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[#C8754B]" />
                  <Button
                    type="button"
                    variant="danger"
                    size="sm"
                    className="h-7 text-xs"
                    leftIcon={<Square className="h-3 w-3" />}
                    onClick={onCancel}
                  >
                    Dừng
                  </Button>
                </div>
              ) : (
                <Tooltip content="Gửi câu hỏi (Enter)" side="top">
                  <button
                    type="button"
                    disabled={!canSend}
                    onClick={handleTriggerSend}
                    aria-label="Gửi câu hỏi"
                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-[#C8754B] text-white transition-colors hover:bg-[#B4623B] disabled:cursor-not-allowed disabled:bg-[#EAE2D9] disabled:text-[#786F68]"
                  >
                    <ArrowUp className="h-3.5 w-3.5" />
                  </button>
                </Tooltip>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
