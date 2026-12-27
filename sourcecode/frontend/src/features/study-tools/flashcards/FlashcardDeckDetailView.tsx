import { ArrowLeft, ListChecks, Pencil, Plus, RotateCcw } from "lucide-react"
import { ConfirmDialog, NameDialog } from "@/components/common/NameDialog"
import { Badge, Button, Dialog } from "@/components/ui"
import type { Flashcard, FlashcardDeck, KnowledgeDocument } from "@/types"
import { cn } from "@/utils/cn"
import { CARD_STYLE_META, isCardDue, type CardFormValues } from "./flashcards-utils"
import { FlashcardEditorForm } from "./FlashcardEditorForm"
import { FlashcardManageList } from "./FlashcardManageList"
import { FlashcardStudyStage } from "./FlashcardStudyStage"

export function FlashcardDeckDetailView({
  activeDeck,
  documents,
  nowTick,
  manageMode,
  onToggleManageMode,
  cardSearch,
  onCardSearchChange,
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
  onRestartStudy,
  onMarkCardStatus,
  onDeduplicateCards,
  editingCardModal,
  onOpenCreateCard,
  onOpenEditCard,
  onCloseCardModal,
  onSaveCardForm,
  renameDeckTarget,
  onOpenRenameDeck,
  onCloseRenameDeck,
  onSubmitRenameDeck,
  cardToDelete,
  onRequestDeleteCard,
  onCancelDeleteCard,
  onConfirmDeleteCard,
  onBackToList,
}: {
  activeDeck: FlashcardDeck
  documents: KnowledgeDocument[]
  nowTick: number
  manageMode: boolean
  onToggleManageMode: () => void
  cardSearch: string
  onCardSearchChange: (value: string) => void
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
  onRestartStudy: () => void
  onMarkCardStatus: (card: Flashcard, outcome: "remembered" | "review") => void
  onDeduplicateCards: () => void
  editingCardModal: { mode: "create" | "edit"; card: Flashcard | null } | null
  onOpenCreateCard: () => void
  onOpenEditCard: (card: Flashcard) => void
  onCloseCardModal: () => void
  onSaveCardForm: (values: CardFormValues) => void
  renameDeckTarget: FlashcardDeck | null
  onOpenRenameDeck: (deck: FlashcardDeck) => void
  onCloseRenameDeck: () => void
  onSubmitRenameDeck: (name: string) => void
  cardToDelete: Flashcard | null
  onRequestDeleteCard: (card: Flashcard) => void
  onCancelDeleteCard: () => void
  onConfirmDeleteCard: () => void
  onBackToList: () => void
}) {
  const totalCards = activeDeck.cards.length
  const rememberedCount = activeDeck.cards.filter((c) => c.status === "remembered").length
  const reviewCount = activeDeck.cards.filter((c) => c.status === "review").length
  const dueCount = activeDeck.cards.filter((c) => isCardDue(c, nowTick)).length
  const styleMeta = CARD_STYLE_META[activeDeck.cardStyle]

  const searchQ = cardSearch.trim().toLowerCase()
  const managedCards = activeDeck.cards.filter((c) => {
    if (!searchQ) return true
    return (
      c.front.toLowerCase().includes(searchQ) ||
      c.back.toLowerCase().includes(searchQ) ||
      (c.example ?? "").toLowerCase().includes(searchQ)
    )
  })

  return (
    <div className="space-y-5">
      {/* Header bộ thẻ */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between border-b border-[#DCE7E4] pb-4">
        <div className="min-w-0 space-y-1">
          <button
            type="button"
            onClick={onBackToList}
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#087F73] hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Danh sách bộ thẻ
          </button>

          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg sm:text-xl font-bold text-[#172B29] break-words">
              {activeDeck.title}
            </h2>
            <button
              type="button"
              onClick={() => onOpenRenameDeck(activeDeck)}
              className="rounded-lg p-1 text-[#647C79] hover:bg-[#F1F6F5] hover:text-[#172B29]"
              title="Đổi tên bộ thẻ"
              aria-label="Đổi tên bộ thẻ"
            >
              <Pencil className="h-3.5 w-3.5" />
            </button>
            <Badge tone="accent">{styleMeta.label}</Badge>
            {activeDeck.isMock ? <Badge tone="neutral">Mô phỏng</Badge> : null}
          </div>

          <p className="text-xs text-[#647C79]">
            {totalCards} thẻ · {activeDeck.documentName || "Toàn bộ workspace"}
            {dueCount > 0 ? ` · ${dueCount} thẻ đến hạn ôn SRS` : ""}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Button
            variant="outline"
            size="sm"
            className="rounded-full"
            leftIcon={<Plus className="h-3.5 w-3.5" />}
            onClick={onOpenCreateCard}
          >
            Thêm thẻ
          </Button>
          <Button
            variant={manageMode ? "default" : "outline"}
            size="sm"
            className={cn(
              "rounded-full",
              manageMode ? "bg-[#087F73] text-white hover:bg-[#076b61]" : "",
            )}
            leftIcon={<ListChecks className="h-3.5 w-3.5" />}
            onClick={onToggleManageMode}
          >
            {manageMode ? "Quay lại học thẻ" : `Quản lý thẻ (${totalCards})`}
          </Button>
          {!manageMode && totalCards > 0 ? (
            <Button
              variant="outline"
              size="sm"
              className="rounded-full"
              leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
              onClick={onRestartStudy}
            >
              Học lại
            </Button>
          ) : null}
        </div>
      </div>

      {/* 3 khối chỉ số tiến độ */}
      <div className="grid grid-cols-3 gap-3">
        <div className="rounded-2xl border border-[#DCE7E4] bg-[#F9FCFB] px-4 py-3 text-center">
          <div className="text-xl sm:text-2xl font-bold text-[#172B29]">{totalCards}</div>
          <div className="mt-0.5 text-[11px] font-medium text-[#647C79]">Tổng thẻ</div>
        </div>
        <div className="rounded-2xl border border-emerald-200/80 bg-emerald-50/50 px-4 py-3 text-center">
          <div className="text-xl sm:text-2xl font-bold text-emerald-700">
            {rememberedCount}
          </div>
          <div className="mt-0.5 text-[11px] font-medium text-emerald-800/80">
            Đã nhớ{totalCards > 0 ? ` (${Math.round((rememberedCount / totalCards) * 100)}%)` : ""}
          </div>
        </div>
        <div className="rounded-2xl border border-amber-200/80 bg-amber-50/50 px-4 py-3 text-center">
          <div className="text-xl sm:text-2xl font-bold text-amber-800">{reviewCount}</div>
          <div className="mt-0.5 text-[11px] font-medium text-amber-900/80">Cần ôn</div>
        </div>
      </div>

      {manageMode ? (
        <FlashcardManageList
          totalCards={totalCards}
          managedCards={managedCards}
          cardSearch={cardSearch}
          onCardSearchChange={onCardSearchChange}
          onDeduplicate={onDeduplicateCards}
          onAddCard={onOpenCreateCard}
          onEditCard={onOpenEditCard}
          onDeleteCard={onRequestDeleteCard}
        />
      ) : (
        <FlashcardStudyStage
          totalCards={totalCards}
          reviewCount={reviewCount}
          rememberedCount={rememberedCount}
          studyFilter={studyFilter}
          onStudyFilterChange={onStudyFilterChange}
          smartReview={smartReview}
          onToggleSmartReview={onToggleSmartReview}
          filteredStudyCards={filteredStudyCards}
          safeCardIdx={safeCardIdx}
          currentCard={currentCard}
          flipped={flipped}
          onToggleFlip={onToggleFlip}
          onPrevCard={onPrevCard}
          onNextCard={onNextCard}
          onMarkStatus={onMarkCardStatus}
          onAddCard={onOpenCreateCard}
          onEditCard={onOpenEditCard}
          onDeleteCard={onRequestDeleteCard}
          documents={documents}
          styleMeta={styleMeta}
          nowTick={nowTick}
        />
      )}

      <Dialog
        open={Boolean(editingCardModal)}
        title={
          editingCardModal?.mode === "edit"
            ? "Chỉnh sửa thẻ Flashcard"
            : "Thêm thẻ mới vào bộ"
        }
        onClose={onCloseCardModal}
        size="md"
      >
        {editingCardModal ? (
          <FlashcardEditorForm
            key={editingCardModal.card?.id ?? "new"}
            initialCard={editingCardModal.card}
            documents={documents}
            defaultDocId={activeDeck.documentId}
            onClose={onCloseCardModal}
            onSave={onSaveCardForm}
          />
        ) : null}
      </Dialog>

      <NameDialog
        open={Boolean(renameDeckTarget)}
        title="Đổi tên bộ thẻ"
        initialName={renameDeckTarget?.title ?? ""}
        confirmLabel="Lưu tên"
        onClose={onCloseRenameDeck}
        onSubmit={onSubmitRenameDeck}
      />

      <ConfirmDialog
        open={Boolean(cardToDelete)}
        title="Xóa thẻ khỏi bộ?"
        description={`Bạn có chắc muốn xóa thẻ "${cardToDelete?.front ?? ""}" không?`}
        onClose={onCancelDeleteCard}
        onConfirm={onConfirmDeleteCard}
      />
    </div>
  )
}
