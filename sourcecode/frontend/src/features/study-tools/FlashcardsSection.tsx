import type { FlashcardDeck, KnowledgeDocument } from "@/types"
import { FlashcardDeckDetailView } from "./flashcards/FlashcardDeckDetailView"
import { FlashcardDeckListView } from "./flashcards/FlashcardDeckListView"
import { useFlashcardsController } from "./flashcards/useFlashcardsController"

export function FlashcardsSection({
  workspaceId,
  documents,
  selectedDocId,
  onSelectDocId,
  decks,
  useBackendHistory,
}: {
  workspaceId: string
  documents: KnowledgeDocument[]
  selectedDocId: string
  onSelectDocId: (docId: string) => void
  decks: FlashcardDeck[]
  useBackendHistory: boolean
}) {
  const ctrl = useFlashcardsController({
    workspaceId,
    documents,
    selectedDocId,
    decks,
    useBackendHistory,
  })

  if (ctrl.activeDeck) {
    const activeDeck = ctrl.activeDeck
    return (
      <FlashcardDeckDetailView
        activeDeck={activeDeck}
        documents={documents}
        nowTick={ctrl.nowTick}
        manageMode={ctrl.manageMode}
        onToggleManageMode={() => ctrl.setManageMode((v) => !v)}
        cardSearch={ctrl.cardSearch}
        onCardSearchChange={ctrl.setCardSearch}
        studyFilter={ctrl.studyFilter}
        onStudyFilterChange={(filter) => {
          ctrl.setStudyFilter(filter)
          ctrl.setCardIndex(0)
          ctrl.setFlipped(false)
        }}
        smartReview={ctrl.smartReview}
        onToggleSmartReview={() => {
          const next = !ctrl.smartReview
          ctrl.setSmartReview(next)
          ctrl.startStudySession(activeDeck, ctrl.studyFilter, next, false)
        }}
        filteredStudyCards={ctrl.filteredStudyCards}
        safeCardIdx={ctrl.safeCardIdx}
        currentCard={ctrl.currentCard}
        flipped={ctrl.flipped}
        onToggleFlip={() => ctrl.setFlipped((v) => !v)}
        onPrevCard={() => {
          ctrl.setFlipped(false)
          ctrl.setCardIndex(
            (i) =>
              (i - 1 + ctrl.filteredStudyCards.length) %
              ctrl.filteredStudyCards.length,
          )
        }}
        onNextCard={() => {
          ctrl.setFlipped(false)
          ctrl.setCardIndex((i) => (i + 1) % ctrl.filteredStudyCards.length)
        }}
        onRestartStudy={() =>
          ctrl.startStudySession(activeDeck, ctrl.studyFilter, ctrl.smartReview, false)
        }
        onMarkCardStatus={(card, outcome) =>
          void ctrl.handleMarkCardStatus(card, outcome)
        }
        onDeduplicateCards={() => void ctrl.handleDeduplicateCards()}
        editingCardModal={ctrl.editingCardModal}
        onOpenCreateCard={() => ctrl.setEditingCardModal({ mode: "create", card: null })}
        onOpenEditCard={(card) => ctrl.setEditingCardModal({ mode: "edit", card })}
        onCloseCardModal={() => ctrl.setEditingCardModal(null)}
        onSaveCardForm={(values) => void ctrl.handleSaveCardForm(values)}
        renameDeckTarget={ctrl.renameDeckTarget}
        onOpenRenameDeck={ctrl.setRenameDeckTarget}
        onCloseRenameDeck={() => ctrl.setRenameDeckTarget(null)}
        onSubmitRenameDeck={ctrl.handleSubmitRenameDeck}
        cardToDelete={ctrl.cardToDelete}
        onRequestDeleteCard={ctrl.setCardToDelete}
        onCancelDeleteCard={() => ctrl.setCardToDelete(null)}
        onConfirmDeleteCard={() => void ctrl.handleConfirmDeleteCard()}
        onBackToList={() => ctrl.setActiveDeckId(null)}
      />
    )
  }

  return (
    <FlashcardDeckListView
      documents={documents}
      selectedDocId={selectedDocId}
      onSelectDocId={onSelectDocId}
      focusPrompt={ctrl.focusPrompt}
      onFocusPromptChange={ctrl.setFocusPrompt}
      cardStyle={ctrl.cardStyle}
      onCardStyleChange={ctrl.setCardStyle}
      countPreset={ctrl.countPreset}
      onCountPresetChange={ctrl.setCountPreset}
      customCount={ctrl.customCount}
      onCustomCountChange={ctrl.setCustomCount}
      effectiveCount={ctrl.effectiveCount}
      isGenerating={ctrl.isGenerating}
      onCancelGenerate={ctrl.handleCancelGenerate}
      onGenerateDeck={() => void ctrl.handleGenerateDeck()}
      decks={decks}
      filteredDecks={ctrl.filteredDecks}
      deckSearch={ctrl.deckSearch}
      onDeckSearchChange={ctrl.setDeckSearch}
      deckFilter={ctrl.deckFilter}
      onDeckFilterChange={ctrl.setDeckFilter}
      needReviewDecksCount={ctrl.needReviewDecksCount}
      masteredDecksCount={ctrl.masteredDecksCount}
      nowTick={ctrl.nowTick}
      onOpenDeckStudy={(deck) =>
        ctrl.startStudySession(deck, "all", ctrl.smartReview, false)
      }
      onOpenDeckManage={(deck) =>
        ctrl.startStudySession(deck, "all", ctrl.smartReview, true)
      }
      newDeckDialogOpen={ctrl.newDeckDialogOpen}
      onOpenNewDeckDialog={() => ctrl.setNewDeckDialogOpen(true)}
      onCloseNewDeckDialog={() => ctrl.setNewDeckDialogOpen(false)}
      onCreateManualDeck={(name) => void ctrl.handleCreateManualDeck(name)}
      renameDeckTarget={ctrl.renameDeckTarget}
      onOpenRenameDeck={ctrl.setRenameDeckTarget}
      onCloseRenameDeck={() => ctrl.setRenameDeckTarget(null)}
      onSubmitRenameDeck={ctrl.handleSubmitRenameDeck}
      deckToDelete={ctrl.deckToDelete}
      onRequestDeleteDeck={ctrl.setDeckToDelete}
      onCancelDeleteDeck={() => ctrl.setDeckToDelete(null)}
      onConfirmDeleteDeck={() => void ctrl.handleConfirmDeleteDeck()}
    />
  )
}
