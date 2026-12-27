import { useEffect, useMemo, useRef, useState } from "react"
import {
  deleteStudyArtifactApi,
  fetchStudyArtifactsApi,
  saveStudyArtifactApi,
  updateStudyArtifactApi,
} from "@/services/api"
import {
  generateStudyFlashcardDeckAsync,
  type StudySourceContext,
} from "@/services/study-service"
import { useAppStore } from "@/store/app-store"
import { nowIso, uid } from "@/utils/format"
import type {
  Flashcard,
  FlashcardDeck,
  FlashcardStyle,
  KnowledgeDocument,
} from "@/types"
import {
  CARD_STYLE_META,
  buildDeckArtifactPayload,
  isCardDue,
  mapArtifactToDeck,
  sortCardsSmart,
} from "./flashcards-utils"
import { useFlashcardsCardActions } from "./useFlashcardsCardActions"

export function useFlashcardsController({
  workspaceId,
  documents,
  selectedDocId,
  decks,
  useBackendHistory,
}: {
  workspaceId: string
  documents: KnowledgeDocument[]
  selectedDocId: string
  decks: FlashcardDeck[]
  useBackendHistory: boolean
}) {
  const flashcards = useAppStore((s) => s.flashcards)
  const upsertFlashcardDeck = useAppStore((s) => s.upsertFlashcardDeck)
  const deleteFlashcardDeck = useAppStore((s) => s.deleteFlashcardDeck)
  const replaceWorkspaceFlashcardDecks = useAppStore(
    (s) => s.replaceWorkspaceFlashcardDecks,
  )
  const toast = useAppStore((s) => s.toast)

  const [focusPrompt, setFocusPrompt] = useState("")
  const [cardStyle, setCardStyle] = useState<FlashcardStyle>("term_definition")
  const [countPreset, setCountPreset] = useState<string>("10")
  const [customCount, setCustomCount] = useState<string>("12")
  const [isGenerating, setIsGenerating] = useState(false)
  const abortRef = useRef<AbortController | null>(null)

  const [deckSearch, setDeckSearch] = useState("")
  const [deckFilter, setDeckFilter] = useState<"all" | "review" | "mastered">("all")
  const [activeDeckId, setActiveDeckId] = useState<string | null>(null)
  const [newDeckDialogOpen, setNewDeckDialogOpen] = useState(false)
  const [renameDeckTarget, setRenameDeckTarget] = useState<FlashcardDeck | null>(null)
  const [deckToDelete, setDeckToDelete] = useState<FlashcardDeck | null>(null)

  const [studyFilter, setStudyFilter] = useState<"all" | "review" | "remembered">("all")
  const [smartReview, setSmartReview] = useState(true)
  const [sessionOrderIds, setSessionOrderIds] = useState<string[] | null>(null)
  const [cardIndex, setCardIndex] = useState(0)
  const [flipped, setFlipped] = useState(false)
  const [manageMode, setManageMode] = useState(false)
  const [cardSearch, setCardSearch] = useState("")
  const [editingCardModal, setEditingCardModal] = useState<{
    mode: "create" | "edit"
    card: Flashcard | null
  } | null>(null)
  const [cardToDelete, setCardToDelete] = useState<Flashcard | null>(null)

  const legacyMigratedRef = useRef(false)
  const [nowTick, setNowTick] = useState(() => Date.now())

  useEffect(() => {
    return () => {
      abortRef.current?.abort()
    }
  }, [])

  useEffect(() => {
    const legacyCards = flashcards.filter((f) => f.workspaceId === workspaceId)
    if (!useBackendHistory) {
      if (!legacyMigratedRef.current && decks.length === 0 && legacyCards.length > 0) {
        legacyMigratedRef.current = true
        const now = nowIso()
        Promise.resolve().then(() => {
          upsertFlashcardDeck({
            id: uid("deck"),
            workspaceId,
            documentId: legacyCards[0]?.documentId ?? null,
            documentName: "Bộ thẻ khởi tạo",
            title: "Bộ thẻ ghi nhớ tổng hợp",
            cardStyle: "term_definition",
            cards: legacyCards,
            createdAt: now,
            updatedAt: now,
            isMock: legacyCards.some((c) => Boolean(c.isMock)),
          })
        })
      }
      return
    }

    let active = true
    fetchStudyArtifactsApi(workspaceId, "flashcard_deck")
      .then((res) => {
        if (!active) return
        const mapped = (res.artifacts ?? [])
          .map(mapArtifactToDeck)
          .filter((item): item is FlashcardDeck => item !== null)
        replaceWorkspaceFlashcardDecks(workspaceId, mapped)
      })
      .catch(() => {
        // Giữ dữ liệu hiện có nếu mạng tạm lỗi
      })
    return () => {
      active = false
    }
  }, [
    workspaceId,
    useBackendHistory,
    replaceWorkspaceFlashcardDecks,
    flashcards,
    decks.length,
    upsertFlashcardDeck,
  ])

  const effectiveCount = useMemo(() => {
    const raw =
      countPreset === "custom" ? Number.parseInt(customCount, 10) : Number(countPreset)
    if (Number.isNaN(raw)) return 10
    return Math.min(Math.max(raw, 1), 40)
  }, [countPreset, customCount])

  const activeDeck = useMemo(
    () => (activeDeckId ? decks.find((d) => d.id === activeDeckId) ?? null : null),
    [decks, activeDeckId],
  )

  const needReviewDecksCount = useMemo(
    () =>
      decks.filter((d) =>
        d.cards.some((c) => c.status === "review" || isCardDue(c, nowTick)),
      ).length,
    [decks, nowTick],
  )

  const masteredDecksCount = useMemo(
    () =>
      decks.filter(
        (d) => d.cards.length > 0 && d.cards.every((c) => c.status === "remembered"),
      ).length,
    [decks],
  )

  const filteredDecks = useMemo(() => {
    const q = deckSearch.trim().toLowerCase()
    return decks.filter((d) => {
      if (deckFilter === "review") {
        const hasPending = d.cards.some(
          (c) => c.status === "review" || isCardDue(c, nowTick),
        )
        if (!hasPending) return false
      } else if (deckFilter === "mastered") {
        const isDone =
          d.cards.length > 0 && d.cards.every((c) => c.status === "remembered")
        if (!isDone) return false
      }
      if (!q) return true
      return (
        d.title.toLowerCase().includes(q) ||
        (d.documentName ?? "").toLowerCase().includes(q) ||
        (d.focusPrompt ?? "").toLowerCase().includes(q)
      )
    })
  }, [decks, deckFilter, deckSearch, nowTick])

  const persistUpdateDeck = async (updated: FlashcardDeck) => {
    const withTime: FlashcardDeck = { ...updated, updatedAt: nowIso() }
    upsertFlashcardDeck(withTime)
    if (!useBackendHistory) return
    try {
      await updateStudyArtifactApi(workspaceId, withTime.id, {
        title: withTime.title,
        data: buildDeckArtifactPayload(withTime),
      })
    } catch {
      try {
        const res = await saveStudyArtifactApi(workspaceId, {
          document_id: withTime.documentId,
          artifact_type: "flashcard_deck",
          title: withTime.title,
          data: buildDeckArtifactPayload(withTime),
        })
        const synced = mapArtifactToDeck(res.artifact)
        if (synced) {
          deleteFlashcardDeck(withTime.id)
          upsertFlashcardDeck(synced)
          if (activeDeckId === withTime.id) setActiveDeckId(synced.id)
        }
      } catch {
        // Giữ trong local store nếu tạm mất kết nối
      }
    }
  }

  const startStudySession = (
    deck: FlashcardDeck,
    filter: "all" | "review" | "remembered",
    useSmart: boolean,
    openManage = false,
  ) => {
    const nowMs = Date.now()
    setNowTick(nowMs)
    const ordered = useSmart ? sortCardsSmart(deck.cards, nowMs) : deck.cards
    setSessionOrderIds(ordered.map((c) => c.id))
    setStudyFilter(filter)
    setCardIndex(0)
    setFlipped(false)
    setManageMode(openManage)
    setCardSearch("")
    setActiveDeckId(deck.id)
  }

  const handleGenerateDeck = async () => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setIsGenerating(true)

    const activeDoc = selectedDocId
      ? documents.find((d) => d.id === selectedDocId) ?? null
      : null
    const ctx: StudySourceContext = {
      workspaceId,
      notebook: null,
      document: activeDoc,
      documentsInScope: activeDoc ? [activeDoc] : documents,
    }

    try {
      const generatedDeck = await generateStudyFlashcardDeckAsync(
        ctx,
        effectiveCount,
        focusPrompt,
        cardStyle,
        controller.signal,
      )
      if (controller.signal.aborted) return

      let savedDeck = generatedDeck
      if (useBackendHistory) {
        try {
          const res = await saveStudyArtifactApi(workspaceId, {
            document_id: generatedDeck.documentId,
            artifact_type: "flashcard_deck",
            title: generatedDeck.title,
            data: buildDeckArtifactPayload(generatedDeck),
          })
          const mapped = mapArtifactToDeck(res.artifact)
          if (mapped) savedDeck = mapped
        } catch {
          // Giữ deck trong store local
        }
      }

      upsertFlashcardDeck(savedDeck)
      startStudySession(savedDeck, "all", smartReview, false)

      toast({
        title: savedDeck.isMock
          ? `Đã tạo bộ "${savedDeck.title}" (Mô phỏng)`
          : `Đã tạo bộ ${savedDeck.cards.length} thẻ bằng AI`,
        description: `Kiểu thẻ: ${CARD_STYLE_META[savedDeck.cardStyle].label}`,
        tone: savedDeck.isMock ? "info" : "success",
      })
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return
      const msg = err instanceof Error && err.message ? err.message : "Vui lòng thử lại sau."
      toast({ title: "Không thể tạo bộ Flashcards", description: msg, tone: "error" })
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null
        setIsGenerating(false)
      }
    }
  }

  const handleCancelGenerate = () => {
    abortRef.current?.abort()
    abortRef.current = null
    setIsGenerating(false)
    toast({ title: "Đã hủy tạo Flashcards AI", tone: "info" })
  }

  const handleCreateManualDeck = async (title: string) => {
    const activeDoc = selectedDocId
      ? documents.find((d) => d.id === selectedDocId) ?? null
      : null
    const now = nowIso()
    const draft: FlashcardDeck = {
      id: uid("deck"),
      workspaceId,
      documentId: activeDoc?.id ?? null,
      documentName: activeDoc?.fileName ?? null,
      title,
      cardStyle,
      cards: [],
      createdAt: now,
      updatedAt: now,
      isMock: false,
    }

    let saved = draft
    if (useBackendHistory) {
      try {
        const res = await saveStudyArtifactApi(workspaceId, {
          document_id: draft.documentId,
          artifact_type: "flashcard_deck",
          title: draft.title,
          data: buildDeckArtifactPayload(draft),
        })
        const mapped = mapArtifactToDeck(res.artifact)
        if (mapped) saved = mapped
      } catch {
        // Fallback local store
      }
    }

    upsertFlashcardDeck(saved)
    startStudySession(saved, "all", smartReview, true)
    setEditingCardModal({ mode: "create", card: null })
    toast({ title: `Đã tạo bộ thẻ "${saved.title}"`, tone: "success" })
  }

  const handleConfirmDeleteDeck = async () => {
    if (!deckToDelete) return
    const target = deckToDelete
    try {
      if (useBackendHistory) {
        await deleteStudyArtifactApi(workspaceId, target.id)
      }
      deleteFlashcardDeck(target.id)
      if (activeDeckId === target.id) setActiveDeckId(null)
      setDeckToDelete(null)
      toast({ title: `Đã xóa bộ thẻ "${target.title}"`, tone: "info" })
    } catch (err) {
      const msg = err instanceof Error && err.message ? err.message : "Vui lòng thử lại sau."
      toast({ title: "Không thể xóa bộ thẻ", description: msg, tone: "error" })
    }
  }

  const orderedSessionCards = useMemo(() => {
    if (!activeDeck) return []
    const byId = new Map(activeDeck.cards.map((c) => [c.id, c]))
    const result: Flashcard[] = []
    if (sessionOrderIds && sessionOrderIds.length > 0) {
      for (const id of sessionOrderIds) {
        const c = byId.get(id)
        if (c) {
          result.push(c)
          byId.delete(id)
        }
      }
    }
    for (const c of byId.values()) result.push(c)
    return result
  }, [activeDeck, sessionOrderIds])

  const filteredStudyCards = useMemo(() => {
    return orderedSessionCards.filter((c) => {
      if (studyFilter === "review") return c.status === "review"
      if (studyFilter === "remembered") return c.status === "remembered"
      return true
    })
  }, [orderedSessionCards, studyFilter])

  const safeCardIdx =
    filteredStudyCards.length > 0
      ? Math.min(cardIndex, filteredStudyCards.length - 1)
      : 0
  const currentCard = filteredStudyCards[safeCardIdx] ?? null

  const cardActions = useFlashcardsCardActions({
    workspaceId,
    documents,
    activeDeck,
    currentCard,
    filteredStudyCardsLength: filteredStudyCards.length,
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
  })

  const handleSubmitRenameDeck = (name: string) => {
    if (!renameDeckTarget) return
    void persistUpdateDeck({ ...renameDeckTarget, title: name })
    toast({ title: "Đã cập nhật tên bộ thẻ", tone: "success" })
  }

  return {
    focusPrompt,
    setFocusPrompt,
    cardStyle,
    setCardStyle,
    countPreset,
    setCountPreset,
    customCount,
    setCustomCount,
    effectiveCount,
    isGenerating,
    deckSearch,
    setDeckSearch,
    deckFilter,
    setDeckFilter,
    activeDeck,
    setActiveDeckId,
    newDeckDialogOpen,
    setNewDeckDialogOpen,
    renameDeckTarget,
    setRenameDeckTarget,
    deckToDelete,
    setDeckToDelete,
    studyFilter,
    setStudyFilter,
    smartReview,
    setSmartReview,
    cardIndex,
    setCardIndex,
    flipped,
    setFlipped,
    manageMode,
    setManageMode,
    cardSearch,
    setCardSearch,
    editingCardModal,
    setEditingCardModal,
    cardToDelete,
    setCardToDelete,
    nowTick,
    needReviewDecksCount,
    masteredDecksCount,
    filteredDecks,
    filteredStudyCards,
    safeCardIdx,
    currentCard,
    startStudySession,
    handleGenerateDeck,
    handleCancelGenerate,
    handleCreateManualDeck,
    handleConfirmDeleteDeck,
    handleSubmitRenameDeck,
    ...cardActions,
  }
}
