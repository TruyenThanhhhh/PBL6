import { Link } from "react-router-dom"
import {
  BookOpen,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  ExternalLink,
  Pencil,
  Plus,
  RotateCcw,
  Trash2,
} from "lucide-react"
import { Badge, Button } from "@/components/ui"
import type { Flashcard, KnowledgeDocument } from "@/types"
import { cn } from "@/utils/cn"
import { CARD_STYLE_META, formatSrsBadge } from "./flashcards-utils"

export function FlashcardStudyStage({
  totalCards,
  reviewCount,
  rememberedCount,
  studyFilter,
  onStudyFilterChange,
  smartReview,
  onToggleSmartReview,
  filteredStudyCards,
  safeCardIdx,
  currentCard,
  flipped,
  onToggleFlip,
  onPrevCard,
  onNextCard,
  onMarkStatus,
  onAddCard,
  onEditCard,
  onDeleteCard,
  documents,
  styleMeta,
  nowTick,
}: {
  totalCards: number
  reviewCount: number
  rememberedCount: number
  studyFilter: "all" | "review" | "remembered"
  onStudyFilterChange: (filter: "all" | "review" | "remembered") => void
  smartReview: boolean
  onToggleSmartReview: () => void
  filteredStudyCards: Flashcard[]
  safeCardIdx: number
  currentCard: Flashcard | null
  flipped: boolean
  onToggleFlip: () => void
  onPrevCard: () => void
  onNextCard: () => void
  onMarkStatus: (card: Flashcard, outcome: "remembered" | "review") => void
  onAddCard: () => void
  onEditCard: (card: Flashcard) => void
  onDeleteCard: (card: Flashcard) => void
  documents: KnowledgeDocument[]
  styleMeta: (typeof CARD_STYLE_META)[keyof typeof CARD_STYLE_META]
  nowTick: number
}) {
  const matchedDoc = currentCard?.citation?.documentId
    ? documents.find((d) => d.id === currentCard.citation?.documentId)
    : undefined
  const citationHref =
    currentCard?.citation?.documentId && matchedDoc && !matchedDoc.mock
      ? `/documents/${currentCard.citation.documentId}?page=${currentCard.citation.pageNumber ?? 1}${
          currentCard.citation.chunkIndex != null
            ? `&chunk=${currentCard.citation.chunkIndex}`
            : ""
        }`
      : null

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="grid flex-1 grid-cols-3 rounded-full bg-[#F1F6F5] p-1">
          {(
            [
              { id: "all", label: `Tất cả (${totalCards})` },
              { id: "review", label: `Cần ôn (${reviewCount})` },
              { id: "remembered", label: `Đã nhớ (${rememberedCount})` },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => onStudyFilterChange(item.id)}
              className={cn(
                "rounded-full px-3 py-1.5 text-xs font-semibold transition-all",
                studyFilter === item.id
                  ? "bg-white text-[#172B29] shadow-xs"
                  : "text-[#647C79] hover:text-[#172B29]",
              )}
            >
              {item.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={onToggleSmartReview}
          className={cn(
            "inline-flex items-center justify-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors shrink-0",
            smartReview
              ? "border-[#087F73]/40 bg-[#E6F3F1] text-[#087F73]"
              : "border-[#DCE7E4] bg-white text-[#647C79] hover:text-[#172B29]",
          )}
          title="Ưu tiên thẻ đánh dấu Cần ôn và thẻ đến hạn Spaced Repetition lên đầu"
        >
          <Clock className="h-3.5 w-3.5" />
          <span>Ôn thông minh SRS: {smartReview ? "Bật" : "Tắt"}</span>
        </button>
      </div>

      {!currentCard ? (
        <div className="rounded-2xl border border-dashed border-[#DCE7E4] bg-[#F9FCFB] px-6 py-10 text-center space-y-3">
          <p className="text-sm font-semibold text-[#172B29]">
            {totalCards === 0
              ? "Bộ thẻ này chưa có thẻ nào."
              : studyFilter === "review"
                ? "Tuyệt vời! Bạn đã ôn hết các thẻ Cần ôn."
                : "Chưa có thẻ nào ở trạng thái Đã nhớ."}
          </p>
          <div className="flex flex-wrap items-center justify-center gap-2">
            {totalCards === 0 ? (
              <Button
                size="sm"
                leftIcon={<Plus className="h-3.5 w-3.5" />}
                onClick={onAddCard}
                className="bg-[#087F73] hover:bg-[#076b61] text-white"
              >
                Thêm thẻ đầu tiên
              </Button>
            ) : (
              <Button
                variant="outline"
                size="sm"
                onClick={() => onStudyFilterChange("all")}
              >
                Xem tất cả thẻ
              </Button>
            )}
          </div>
        </div>
      ) : (
        <div className="mx-auto max-w-2xl space-y-4">
          {/* Bộ đếm + thanh tiến trình phiên học */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs text-[#647C79]">
              <span>
                Thẻ{" "}
                <strong className="text-[#172B29]">
                  {safeCardIdx + 1} / {filteredStudyCards.length}
                </strong>
              </span>
              <span className="inline-flex items-center gap-1.5 text-[11px]">
                <Clock className="h-3 w-3 text-[#087F73]" />
                {formatSrsBadge(currentCard, nowTick)}
              </span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#EAF2F0]">
              <div
                className="h-full rounded-full bg-[#087F73] transition-all duration-300"
                style={{
                  width: `${Math.round(((safeCardIdx + 1) / filteredStudyCards.length) * 100)}%`,
                }}
              />
            </div>
          </div>

          {/* Khung thẻ Flashcard lật tương tác */}
          <div
            role="button"
            tabIndex={0}
            onClick={onToggleFlip}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault()
                onToggleFlip()
              }
            }}
            className={cn(
              "group relative flex min-h-[270px] sm:min-h-[300px] w-full cursor-pointer flex-col justify-between rounded-3xl border-2 p-5 sm:p-7 transition-all duration-200 select-none",
              flipped
                ? "border-[#087F73] bg-gradient-to-b from-[#F4FAF9] to-white shadow-md shadow-[#087F73]/10"
                : "border-[#DCE7E4] bg-white shadow-xs hover:border-[#087F73]/50 hover:shadow-md",
            )}
          >
            <div className="flex items-center justify-between gap-2">
              <Badge
                tone={
                  currentCard.status === "remembered"
                    ? "success"
                    : currentCard.status === "review"
                      ? "warning"
                      : "neutral"
                }
              >
                {currentCard.status === "remembered"
                  ? "Đã nhớ"
                  : currentCard.status === "review"
                    ? "Cần ôn"
                    : "Mới"}
              </Badge>

              <span
                className={cn(
                  "rounded-full px-3 py-1 text-[10px] sm:text-[11px] font-bold uppercase tracking-wider",
                  flipped
                    ? "bg-[#087F73] text-white"
                    : "bg-[#F1F6F5] text-[#647C79]",
                )}
              >
                {flipped ? styleMeta.backHeader : styleMeta.frontHeader}
              </span>

              <div
                className="flex items-center gap-1"
                onClick={(e) => e.stopPropagation()}
              >
                <button
                  type="button"
                  onClick={() => onEditCard(currentCard)}
                  className="rounded-lg p-1.5 text-[#647C79] hover:bg-[#F1F6F5] hover:text-[#087F73]"
                  title="Chỉnh sửa thẻ này"
                  aria-label="Chỉnh sửa thẻ này"
                >
                  <Pencil className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => onDeleteCard(currentCard)}
                  className="rounded-lg p-1.5 text-[#647C79] hover:bg-red-50 hover:text-red-600"
                  title="Xóa thẻ này"
                  aria-label="Xóa thẻ này"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            <div className="my-auto py-4 text-center space-y-3">
              <p
                className={cn(
                  "font-bold leading-relaxed text-[#172B29] break-words",
                  flipped ? "text-base sm:text-xl" : "text-xl sm:text-2xl",
                )}
              >
                {flipped ? currentCard.back : currentCard.front}
              </p>

              {flipped && currentCard.example ? (
                <div className="mx-auto max-w-lg rounded-xl border border-[#DCE7E4] bg-white/90 px-3.5 py-2 text-xs text-[#647C79]">
                  <span className="font-semibold text-[#087F73]">Ví dụ / Ngữ cảnh: </span>
                  <span className="text-[#172B29]">{currentCard.example}</span>
                </div>
              ) : null}

              {flipped && currentCard.citation?.documentName ? (
                <div
                  className="flex items-center justify-center pt-1"
                  onClick={(e) => e.stopPropagation()}
                >
                  {citationHref ? (
                    <Link
                      to={citationHref}
                      className="inline-flex items-center gap-1.5 rounded-full border border-[#DCE7E4] bg-white px-3 py-1 text-[11px] font-medium text-[#087F73] hover:bg-[#E6F3F1] transition-colors"
                    >
                      <BookOpen className="h-3 w-3" />
                      <span>
                        {currentCard.citation.documentName} · Trang{" "}
                        {currentCard.citation.pageNumber ?? 1}
                      </span>
                      <ExternalLink className="h-3 w-3" />
                    </Link>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-[#DCE7E4] bg-white px-3 py-1 text-[11px] text-[#647C79]">
                      <BookOpen className="h-3 w-3" />
                      <span>
                        {currentCard.citation.documentName} · Trang{" "}
                        {currentCard.citation.pageNumber ?? 1}
                      </span>
                    </span>
                  )}
                </div>
              ) : null}
            </div>

            <div className="flex items-center justify-center gap-1.5 text-[11px] text-[#647C79]">
              <RotateCcw className="h-3 w-3" />
              <span>
                {flipped
                  ? "Nhấn để quay lại mặt trước (hoặc phím Space)"
                  : `${styleMeta.hint} (hoặc phím Space)`}
              </span>
            </div>
          </div>

          {/* Thanh điều khiển dưới cùng */}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <Button
              variant="outline"
              size="sm"
              className="rounded-full px-4"
              leftIcon={<ChevronLeft className="h-3.5 w-3.5" />}
              onClick={onPrevCard}
            >
              Trước
            </Button>

            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
                onClick={() => onMarkStatus(currentCard, "review")}
                className="rounded-full border-amber-300 bg-white px-4 text-amber-800 hover:bg-amber-50"
              >
                Cần ôn
              </Button>
              <Button
                size="sm"
                leftIcon={<Check className="h-3.5 w-3.5" />}
                onClick={() => onMarkStatus(currentCard, "remembered")}
                className="rounded-full bg-[#087F73] px-5 text-white shadow-xs hover:bg-[#076b61]"
              >
                Đã nhớ
              </Button>
            </div>

            <Button
              variant="outline"
              size="sm"
              className="rounded-full px-4"
              onClick={onNextCard}
            >
              <span>Tiếp</span>
              <ChevronRight className="ml-1 h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
