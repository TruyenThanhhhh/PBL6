import {
  ArrowRight,
  Layers,
  Pencil,
  Plus,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react"
import { ConfirmDialog, NameDialog } from "@/components/common/NameDialog"
import { Badge, Button, Input, Select } from "@/components/ui"
import type { FlashcardDeck, FlashcardStyle, KnowledgeDocument } from "@/types"
import { cn } from "@/utils/cn"
import { relativeTime } from "@/utils/format"
import { CARD_STYLE_META, isCardDue } from "./flashcards-utils"

export function FlashcardDeckListView({
  documents,
  selectedDocId,
  onSelectDocId,
  focusPrompt,
  onFocusPromptChange,
  cardStyle,
  onCardStyleChange,
  countPreset,
  onCountPresetChange,
  customCount,
  onCustomCountChange,
  effectiveCount,
  isGenerating,
  onCancelGenerate,
  onGenerateDeck,
  decks,
  filteredDecks,
  deckSearch,
  onDeckSearchChange,
  deckFilter,
  onDeckFilterChange,
  needReviewDecksCount,
  masteredDecksCount,
  nowTick,
  onOpenDeckStudy,
  onOpenDeckManage,
  newDeckDialogOpen,
  onOpenNewDeckDialog,
  onCloseNewDeckDialog,
  onCreateManualDeck,
  renameDeckTarget,
  onOpenRenameDeck,
  onCloseRenameDeck,
  onSubmitRenameDeck,
  deckToDelete,
  onRequestDeleteDeck,
  onCancelDeleteDeck,
  onConfirmDeleteDeck,
}: {
  documents: KnowledgeDocument[]
  selectedDocId: string
  onSelectDocId: (docId: string) => void
  focusPrompt: string
  onFocusPromptChange: (value: string) => void
  cardStyle: FlashcardStyle
  onCardStyleChange: (value: FlashcardStyle) => void
  countPreset: string
  onCountPresetChange: (value: string) => void
  customCount: string
  onCustomCountChange: (value: string) => void
  effectiveCount: number
  isGenerating: boolean
  onCancelGenerate: () => void
  onGenerateDeck: () => void
  decks: FlashcardDeck[]
  filteredDecks: FlashcardDeck[]
  deckSearch: string
  onDeckSearchChange: (value: string) => void
  deckFilter: "all" | "review" | "mastered"
  onDeckFilterChange: (value: "all" | "review" | "mastered") => void
  needReviewDecksCount: number
  masteredDecksCount: number
  nowTick: number
  onOpenDeckStudy: (deck: FlashcardDeck) => void
  onOpenDeckManage: (deck: FlashcardDeck) => void
  newDeckDialogOpen: boolean
  onOpenNewDeckDialog: () => void
  onCloseNewDeckDialog: () => void
  onCreateManualDeck: (name: string) => void
  renameDeckTarget: FlashcardDeck | null
  onOpenRenameDeck: (deck: FlashcardDeck) => void
  onCloseRenameDeck: () => void
  onSubmitRenameDeck: (name: string) => void
  deckToDelete: FlashcardDeck | null
  onRequestDeleteDeck: (deck: FlashcardDeck) => void
  onCancelDeleteDeck: () => void
  onConfirmDeleteDeck: () => void
}) {
  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold text-[#172B29]">Flashcards AI</h2>
          <p className="mt-0.5 text-xs text-[#647C79]">
            Quản lý các bộ thẻ ghi nhớ độc lập theo chủ đề, kiểu thẻ và chế độ ôn tập thông minh SRS.
          </p>
        </div>
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#F1F6F5] text-[#087F73]">
          <Layers className="h-4.5 w-4.5" />
        </div>
      </div>

      {/* Form tạo bộ thẻ mới */}
      <div className="rounded-2xl border border-[#DCE7E4] bg-[#FBFDFC] p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-[#172B29]">Tạo bộ Flashcards mới</h3>
          <Button
            type="button"
            variant="outline"
            size="sm"
            leftIcon={<Plus className="h-3.5 w-3.5" />}
            onClick={onOpenNewDeckDialog}
            className="h-8 text-xs"
          >
            Tạo bộ thủ công
          </Button>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="fc-focus-input"
            className="block text-xs font-medium text-[#647C79]"
          >
            Chủ đề / Tên bộ thẻ (không bắt buộc)
          </label>
          <Input
            id="fc-focus-input"
            value={focusPrompt}
            disabled={isGenerating}
            onChange={(e) => onFocusPromptChange(e.target.value)}
            placeholder="VD: Từ vựng N3 – Bài 1, Ngữ pháp chương 2..."
            className="bg-white"
          />
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="space-y-1.5">
            <label
              htmlFor="fc-doc-select"
              className="block text-xs font-medium text-[#647C79]"
            >
              Tài liệu nguồn
            </label>
            <Select
              id="fc-doc-select"
              disabled={isGenerating}
              value={selectedDocId}
              onChange={(e) => onSelectDocId(e.target.value)}
              className="bg-white text-xs"
            >
              <option value="">Tất cả tài liệu ({documents.length})</option>
              {documents.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.fileName}
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="fc-style-select"
              className="block text-xs font-medium text-[#647C79]"
            >
              Kiểu thẻ Flashcard
            </label>
            <Select
              id="fc-style-select"
              disabled={isGenerating}
              value={cardStyle}
              onChange={(e) => onCardStyleChange(e.target.value as FlashcardStyle)}
              className="bg-white text-xs"
            >
              <option value="term_definition">Thuật ngữ – Định nghĩa</option>
              <option value="vocabulary">Từ vựng – Nghĩa</option>
              <option value="qa">Câu hỏi – Trả lời</option>
              <option value="cloze">Điền khuyết – Ghi nhớ</option>
            </Select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="fc-count-select"
              className="block text-xs font-medium text-[#647C79]"
            >
              Số lượng thẻ
            </label>
            <Select
              id="fc-count-select"
              disabled={isGenerating}
              value={countPreset}
              onChange={(e) => onCountPresetChange(e.target.value)}
              className="bg-white text-xs"
            >
              <option value="5">5 thẻ</option>
              <option value="10">10 thẻ</option>
              <option value="15">15 thẻ</option>
              <option value="20">20 thẻ</option>
              <option value="30">30 thẻ</option>
              <option value="custom">Tùy chọn số thẻ...</option>
            </Select>
          </div>

          {countPreset === "custom" ? (
            <div className="space-y-1.5">
              <label
                htmlFor="fc-custom-count-input"
                className="block text-xs font-medium text-[#647C79]"
              >
                Nhập số thẻ (1–40)
              </label>
              <Input
                id="fc-custom-count-input"
                type="number"
                min={1}
                max={40}
                disabled={isGenerating}
                value={customCount}
                onChange={(e) => onCustomCountChange(e.target.value)}
                className="bg-white text-xs"
              />
            </div>
          ) : (
            <div className="hidden lg:block" />
          )}
        </div>

        <div className="flex items-center justify-end gap-2 pt-1">
          {isGenerating ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              leftIcon={<X className="h-3.5 w-3.5" />}
              onClick={onCancelGenerate}
            >
              Hủy
            </Button>
          ) : null}
          <Button
            size="sm"
            leftIcon={<Sparkles className="h-3.5 w-3.5" />}
            loading={isGenerating}
            onClick={onGenerateDeck}
            className="bg-[#087F73] hover:bg-[#076b61] text-white"
          >
            {isGenerating
              ? `Đang tạo ${effectiveCount} thẻ...`
              : `Tạo ${effectiveCount} Flashcards AI`}
          </Button>
        </div>
      </div>

      {/* Danh sách Bộ thẻ của tôi */}
      <div className="space-y-3">
        <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
          <h3 className="text-sm font-bold text-[#172B29]">
            Bộ thẻ của tôi ({decks.length})
          </h3>

          <div className="flex flex-wrap items-center gap-2">
            {decks.length >= 2 ? (
              <div className="relative w-full sm:w-52">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#647C79]" />
                <Input
                  value={deckSearch}
                  onChange={(e) => onDeckSearchChange(e.target.value)}
                  placeholder="Tìm bộ thẻ..."
                  className="h-8 pl-8 text-xs"
                />
              </div>
            ) : null}

            <div className="inline-flex rounded-full border border-[#DCE7E4] bg-white p-0.5 text-xs">
              {(
                [
                  { id: "all", label: `Tất cả (${decks.length})` },
                  { id: "review", label: `Cần ôn (${needReviewDecksCount})` },
                  { id: "mastered", label: `Đã thuộc (${masteredDecksCount})` },
                ] as const
              ).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onDeckFilterChange(item.id)}
                  className={cn(
                    "rounded-full px-3 py-1 font-medium transition-colors",
                    deckFilter === item.id
                      ? "bg-[#172B29] text-white"
                      : "text-[#647C79] hover:text-[#172B29]",
                  )}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {decks.length === 0 ? (
          <p className="rounded-xl border border-dashed border-[#DCE7E4] bg-[#F9FCFB] px-4 py-6 text-center text-xs text-[#647C79]">
            Chưa có bộ thẻ Flashcards nào trong workspace này. Hãy chọn tài liệu, kiểu thẻ và số lượng ở khung trên để tạo bộ thẻ đầu tiên.
          </p>
        ) : filteredDecks.length === 0 ? (
          <p className="rounded-xl border border-dashed border-[#DCE7E4] bg-[#F9FCFB] px-4 py-6 text-center text-xs text-[#647C79]">
            Không có bộ thẻ nào phù hợp bộ lọc hiện tại.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
            {filteredDecks.map((deck) => {
              const total = deck.cards.length
              const remembered = deck.cards.filter(
                (c) => c.status === "remembered",
              ).length
              const review = deck.cards.filter((c) => c.status === "review").length
              const due = deck.cards.filter((c) => isCardDue(c, nowTick)).length
              const progressPct = total > 0 ? Math.round((remembered / total) * 100) : 0

              return (
                <div
                  key={deck.id}
                  className="flex flex-col justify-between rounded-2xl border border-[#DCE7E4] bg-white p-4 transition-all hover:border-[#087F73]/40 hover:shadow-xs space-y-3"
                >
                  <div className="space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 space-y-1">
                        <h4 className="text-sm font-bold text-[#172B29] line-clamp-1">
                          {deck.title}
                        </h4>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge tone="accent">
                            {CARD_STYLE_META[deck.cardStyle].label}
                          </Badge>
                          {deck.isMock ? <Badge tone="neutral">Mô phỏng</Badge> : null}
                          {review > 0 ? (
                            <Badge tone="warning">{review} Cần ôn</Badge>
                          ) : due > 0 ? (
                            <Badge tone="neutral">{due} đến hạn ôn</Badge>
                          ) : total > 0 && remembered === total ? (
                            <Badge tone="success">Đã thuộc hết</Badge>
                          ) : null}
                        </div>
                      </div>

                      <div className="flex items-center gap-0.5 shrink-0">
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          className="h-7 w-7 text-[#647C79] hover:text-[#087F73]"
                          onClick={() => onOpenRenameDeck(deck)}
                          aria-label={`Đổi tên ${deck.title}`}
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          className="h-7 w-7 text-[#647C79] hover:text-red-600"
                          onClick={() => onRequestDeleteDeck(deck)}
                          aria-label={`Xóa bộ thẻ ${deck.title}`}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>

                    <p className="text-xs text-[#647C79] line-clamp-1">
                      {total} thẻ · {deck.documentName || "Toàn bộ workspace"}
                    </p>

                    <div className="space-y-1">
                      <div className="flex items-center justify-between text-[11px] text-[#647C79]">
                        <span>
                          Đã nhớ{" "}
                          <strong className="text-[#172B29]">
                            {remembered}/{total}
                          </strong>
                        </span>
                        <span>{progressPct}%</span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#EAF2F0]">
                        <div
                          className="h-full rounded-full bg-[#087F73] transition-all"
                          style={{ width: `${progressPct}%` }}
                        />
                      </div>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-[#DCE7E4]/60">
                    <span className="text-[11px] text-[#647C79]">
                      {deck.lastStudiedAt
                        ? `Học ${relativeTime(deck.lastStudiedAt)}`
                        : `Tạo ${relativeTime(deck.createdAt)}`}
                    </span>

                    <div className="flex items-center gap-1.5">
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-8 text-xs"
                        onClick={() => onOpenDeckManage(deck)}
                      >
                        Quản lý thẻ
                      </Button>
                      <Button
                        size="sm"
                        className="h-8 bg-[#087F73] hover:bg-[#076b61] text-white text-xs"
                        onClick={() => onOpenDeckStudy(deck)}
                      >
                        <span>Học ngay</span>
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>

      <NameDialog
        open={newDeckDialogOpen}
        title="Tạo bộ thẻ Flashcard thủ công"
        description="Đặt tên bộ thẻ mới theo bài học hoặc chuyên đề để dễ quản lý và ôn tập."
        initialName=""
        confirmLabel="Tạo bộ thẻ"
        onClose={onCloseNewDeckDialog}
        onSubmit={onCreateManualDeck}
      />

      <NameDialog
        open={Boolean(renameDeckTarget)}
        title="Đổi tên bộ thẻ"
        initialName={renameDeckTarget?.title ?? ""}
        confirmLabel="Lưu tên"
        onClose={onCloseRenameDeck}
        onSubmit={onSubmitRenameDeck}
      />

      <ConfirmDialog
        open={Boolean(deckToDelete)}
        title="Xóa bộ thẻ Flashcards?"
        description={`Bạn có chắc muốn xóa bộ "${deckToDelete?.title ?? ""}" cùng toàn bộ ${
          deckToDelete?.cards.length ?? 0
        } thẻ bên trong?`}
        onClose={onCancelDeleteDeck}
        onConfirm={onConfirmDeleteDeck}
      />
    </div>
  )
}
