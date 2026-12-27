import { useEffect } from "react"
import { useAppStore } from "@/store/app-store"
import type { Flashcard, FlashcardDeck, KnowledgeDocument } from "@/types"
import { uid } from "@/utils/format"
import { computeNextIntervalDays, type CardFormValues } from "./flashcards-utils"

export function useFlashcardsCardActions({
  workspaceId,
  documents,
  activeDeck,
  currentCard,
  filteredStudyCardsLength,
  studyFilter,
  manageMode,
  editingCardModal,
  renameDeckTarget,
  deckToDelete,
  cardToDelete,
  setNowTick,
  setFlipped,
  setCardIndex,
  setSessionOrderIds,
  setEditingCardModal,
  setCardToDelete,
  persistUpdateDeck,
}: {
  workspaceId: string
  documents: KnowledgeDocument[]
  activeDeck: FlashcardDeck | null
  currentCard: Flashcard | null
  filteredStudyCardsLength: number
  studyFilter: "all" | "review" | "remembered"
  manageMode: boolean
  editingCardModal: { mode: "create" | "edit"; card: Flashcard | null } | null
  renameDeckTarget: FlashcardDeck | null
  deckToDelete: FlashcardDeck | null
  cardToDelete: Flashcard | null
  setNowTick: (value: number) => void
  setFlipped: React.Dispatch<React.SetStateAction<boolean>>
  setCardIndex: React.Dispatch<React.SetStateAction<number>>
  setSessionOrderIds: React.Dispatch<React.SetStateAction<string[] | null>>
  setEditingCardModal: (
    value: { mode: "create" | "edit"; card: Flashcard | null } | null,
  ) => void
  setCardToDelete: (value: Flashcard | null) => void
  persistUpdateDeck: (updated: FlashcardDeck) => Promise<void>
}) {
  const toast = useAppStore((s) => s.toast)

  // Hỗ trợ phím tắt lật / chuyển thẻ khi đang học
  useEffect(() => {
    if (
      !activeDeck ||
      !currentCard ||
      manageMode ||
      editingCardModal ||
      renameDeckTarget ||
      deckToDelete ||
      cardToDelete
    ) {
      return
    }
    const total = filteredStudyCardsLength
    if (total === 0) return

    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return
      if (e.code === "Space") {
        e.preventDefault()
        setFlipped((v) => !v)
      } else if (e.key === "ArrowLeft") {
        e.preventDefault()
        setFlipped(false)
        setCardIndex((prev) => (prev - 1 + total) % total)
      } else if (e.key === "ArrowRight") {
        e.preventDefault()
        setFlipped(false)
        setCardIndex((prev) => (prev + 1) % total)
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [
    activeDeck,
    currentCard,
    manageMode,
    editingCardModal,
    renameDeckTarget,
    deckToDelete,
    cardToDelete,
    filteredStudyCardsLength,
    setFlipped,
    setCardIndex,
  ])

  const handleMarkCardStatus = async (
    card: Flashcard,
    outcome: "remembered" | "review",
  ) => {
    if (!activeDeck) return
    const nowMs = Date.now()
    setNowTick(nowMs)
    const now = new Date(nowMs).toISOString()

    const nextInterval =
      outcome === "remembered"
        ? computeNextIntervalDays(card.intervalDays ?? 0)
        : 0
    const nextReviewAt =
      outcome === "remembered"
        ? new Date(nowMs + nextInterval * 86_400_000).toISOString()
        : now

    const updatedCards = activeDeck.cards.map((c) =>
      c.id === card.id
        ? {
            ...c,
            status: outcome,
            reviewCount: (c.reviewCount ?? 0) + 1,
            intervalDays: nextInterval,
            lastReviewedAt: now,
            nextReviewAt,
          }
        : c,
    )

    const nextLenAfterFilter = updatedCards.filter((c) => {
      if (studyFilter === "review") return c.status === "review"
      if (studyFilter === "remembered") return c.status === "remembered"
      return true
    }).length

    setFlipped(false)
    if (nextLenAfterFilter === 0) {
      setCardIndex(0)
    } else if (
      (studyFilter === "review" && outcome === "remembered") ||
      (studyFilter === "remembered" && outcome === "review")
    ) {
      setCardIndex((prev) => Math.min(prev, nextLenAfterFilter - 1))
    } else {
      setCardIndex((prev) => (prev + 1) % nextLenAfterFilter)
    }

    await persistUpdateDeck({
      ...activeDeck,
      cards: updatedCards,
      lastStudiedAt: now,
    })
  }

  const handleSaveCardForm = async (values: CardFormValues) => {
    if (!activeDeck || !editingCardModal) return
    const linkedDoc = values.documentId
      ? documents.find((d) => d.id === values.documentId) ?? null
      : null

    const nextCitation = linkedDoc
      ? {
          documentId: linkedDoc.id,
          documentName: linkedDoc.fileName,
          pageNumber: values.pageNumber,
          chunkIndex: editingCardModal.card?.citation?.chunkIndex ?? 0,
          snippet: editingCardModal.card?.citation?.snippet,
        }
      : null

    if (editingCardModal.mode === "edit" && editingCardModal.card) {
      const targetId = editingCardModal.card.id
      const updatedCards = activeDeck.cards.map((c) =>
        c.id === targetId
          ? {
              ...c,
              front: values.front,
              back: values.back,
              example: values.example || undefined,
              documentId: values.documentId,
              citation: nextCitation,
            }
          : c,
      )
      setEditingCardModal(null)
      await persistUpdateDeck({ ...activeDeck, cards: updatedCards })
      toast({ title: "Đã cập nhật thẻ Flashcard", tone: "success" })
      return
    }

    const newCard: Flashcard = {
      id: uid("fc"),
      workspaceId,
      deckId: activeDeck.id,
      documentId: values.documentId,
      front: values.front,
      back: values.back,
      example: values.example || undefined,
      cardStyle: activeDeck.cardStyle,
      citation: nextCitation,
      status: "new",
      reviewCount: 0,
      intervalDays: 0,
      isMock: false,
    }
    const updatedCards = [newCard, ...activeDeck.cards]
    setSessionOrderIds((prev) => [newCard.id, ...(prev ?? [])])
    setCardIndex(0)
    setFlipped(false)
    setEditingCardModal(null)
    await persistUpdateDeck({ ...activeDeck, cards: updatedCards })
    toast({ title: "Đã thêm thẻ mới vào bộ", tone: "success" })
  }

  const handleConfirmDeleteCard = async () => {
    if (!activeDeck || !cardToDelete) return
    const remaining = activeDeck.cards.filter((c) => c.id !== cardToDelete.id)
    setCardToDelete(null)
    setFlipped(false)
    setCardIndex((prev) => Math.max(0, Math.min(prev, remaining.length - 1)))
    await persistUpdateDeck({ ...activeDeck, cards: remaining })
    toast({ title: "Đã xóa thẻ khỏi bộ", tone: "info" })
  }

  const handleDeduplicateCards = async () => {
    if (!activeDeck) return
    const seen = new Map<string, Flashcard>()
    const deduped: Flashcard[] = []
    let removed = 0
    for (const card of activeDeck.cards) {
      const key = card.front.trim().toLowerCase().replace(/\s+/g, " ")
      if (!seen.has(key)) {
        seen.set(key, card)
        deduped.push(card)
      } else {
        removed += 1
      }
    }
    if (removed === 0) {
      toast({ title: "Không có thẻ trùng lặp trong bộ này", tone: "info" })
      return
    }
    setCardIndex(0)
    await persistUpdateDeck({ ...activeDeck, cards: deduped })
    toast({ title: `Đã loại bỏ ${removed} thẻ trùng lặp`, tone: "success" })
  }

  return {
    handleMarkCardStatus,
    handleSaveCardForm,
    handleConfirmDeleteCard,
    handleDeduplicateCards,
  }
}
