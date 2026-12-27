import { useNavigate } from "react-router-dom"
import { saveStudyArtifactApi, saveWorkspaceNoteApi } from "@/services/api"
import { getAuthToken } from "@/services/auth-service"
import {
  generateStudyFlashcardDeckAsync,
  generateStudyMindmapAsync,
  generateStudyPlanAsync,
  generateStudyQuizAsync,
  type StudySourceContext,
} from "@/services/study-service"
import { useAppStore } from "@/store/app-store"
import type { ChatMessage, Conversation, KnowledgeDocument, Notebook } from "@/types"
import { nowIso, uid } from "@/utils/format"
import { parseMessageSuggestions, type StudyFromMessageKind } from "./chat-utils"

export function useChatStudyActions({
  currentWsId,
  conversation,
  workspaceNotebooks,
  workspaceDocuments,
  selectedNotebookId,
  scopedAttachedDocIds,
  backendOnline,
  findPrecedingUserPrompt,
  onPinnedMessage,
}: {
  currentWsId: string
  conversation: Conversation | null
  workspaceNotebooks: Notebook[]
  workspaceDocuments: KnowledgeDocument[]
  selectedNotebookId: string | null
  scopedAttachedDocIds: string[]
  backendOnline: boolean
  findPrecedingUserPrompt: (assistantMsgId: string) => string | null
  onPinnedMessage: (msgId: string) => void
}) {
  const navigate = useNavigate()
  const saveNote = useAppStore((s) => s.saveNote)
  const upsertQuiz = useAppStore((s) => s.upsertQuiz)
  const upsertFlashcardDeck = useAppStore((s) => s.upsertFlashcardDeck)
  const addStudyTask = useAppStore((s) => s.addStudyTask)
  const toast = useAppStore((s) => s.toast)

  const handleCreateStudyFromMessage = async (
    msg: ChatMessage,
    kind: StudyFromMessageKind,
  ) => {
    const { mainContent } = parseMessageSuggestions(msg.content)
    const effectiveContent = mainContent || msg.content
    const promptTitle = findPrecedingUserPrompt(msg.id) || conversation?.title || "Nội dung AI"
    const citedDocId = msg.citations[0]?.documentId ?? workspaceDocuments[0]?.id ?? null
    const citedDoc = workspaceDocuments.find((d) => d.id === citedDocId) ?? null
    const ctx: StudySourceContext = {
      workspaceId: currentWsId,
      notebook: workspaceNotebooks.find((n) => n.id === selectedNotebookId) ?? null,
      document: citedDoc,
      documentsInScope: workspaceDocuments,
    }

    if (kind === "summary") {
      saveNote({
        id: uid("note"),
        workspaceId: currentWsId,
        notebookId: selectedNotebookId,
        documentId: citedDocId,
        title: `Tóm tắt: ${promptTitle.slice(0, 48)}`,
        content: effectiveContent,
        updatedAt: nowIso(),
      })
      toast({ title: "Đã lưu vào Học liệu", tone: "success" })
      navigate("/study?tab=notes")
      return
    }

    if (kind === "quiz") {
      toast({ title: "AI đang soạn bộ câu hỏi Quiz...", tone: "info" })
      try {
        const quiz = await generateStudyQuizAsync(ctx, "medium", 5, promptTitle.slice(0, 50))
        upsertQuiz({ ...quiz, title: `Quiz: ${promptTitle.slice(0, 40)}` })
        toast({ title: "Đã tạo bộ câu hỏi Quiz AI thành công", tone: "success" })
        navigate("/study?tab=quiz")
      } catch {
        toast({ title: "Không thể tạo Quiz lúc này", tone: "error" })
      }
      return
    }

    if (kind === "flashcards") {
      toast({ title: "AI đang tạo bộ Flashcards...", tone: "info" })
      try {
        const deck = await generateStudyFlashcardDeckAsync(ctx, 10, promptTitle.slice(0, 50))
        let savedDeck = deck
        if (getAuthToken() && backendOnline) {
          try {
            const saved = await saveStudyArtifactApi(currentWsId, {
              document_id: deck.documentId,
              artifact_type: "flashcard_deck",
              title: deck.title,
              data: {
                documentName: deck.documentName ?? null,
                cardStyle: deck.cardStyle,
                focusPrompt: deck.focusPrompt ?? "",
                cards: deck.cards,
                updatedAt: deck.updatedAt,
                lastStudiedAt: deck.lastStudiedAt ?? null,
                isMock: Boolean(deck.isMock),
              },
            })
            savedDeck = { ...deck, id: saved.artifact.id }
          } catch {
            // Lưu local nếu API artifact tạm thời lỗi
          }
        }
        upsertFlashcardDeck(savedDeck)
        toast({
          title: `Đã tạo bộ ${savedDeck.cards.length} Flashcards AI thành công`,
          tone: "success",
        })
        navigate("/study?tab=flashcards")
      } catch {
        toast({ title: "Không thể tạo Flashcards lúc này", tone: "error" })
      }
      return
    }

    if (kind === "mindmap") {
      toast({ title: "AI đang kiến tạo Sơ đồ tư duy...", tone: "info" })
      try {
        await generateStudyMindmapAsync(ctx, promptTitle.slice(0, 50))
        toast({ title: "Đã tạo Sơ đồ tư duy AI thành công", tone: "success" })
        navigate("/study?tab=mindmap")
      } catch {
        toast({ title: "Không thể tạo Mindmap lúc này", tone: "error" })
      }
      return
    }

    if (kind === "plan") {
      toast({ title: "AI đang thiết kế Lộ trình học tập...", tone: "info" })
      try {
        const today = new Date().toISOString().slice(0, 10)
        const res = await generateStudyPlanAsync(ctx, today, 7, promptTitle.slice(0, 50))
        for (const item of res.tasks) {
          addStudyTask(item)
        }
        toast({
          title: `Đã tạo ${res.tasks.length} nhiệm vụ học tập thành công`,
          tone: "success",
        })
        navigate("/study?tab=plan")
      } catch {
        toast({ title: "Không thể tạo lộ trình học tập lúc này", tone: "error" })
      }
    }
  }

  const handlePinAnswerToNote = async (msg: ChatMessage) => {
    const { mainContent } = parseMessageSuggestions(msg.content)
    const cleanBody = (mainContent || msg.content || "").trim()
    if (!cleanBody) return
    const promptTitle = findPrecedingUserPrompt(msg.id) || conversation?.title || "Ghi chú AI"
    const cleanTitle = promptTitle.length > 64 ? `${promptTitle.slice(0, 61)}...` : promptTitle
    const citedDocId = msg.citations[0]?.documentId ?? scopedAttachedDocIds[0] ?? null
    saveNote({
      id: uid("note"),
      workspaceId: currentWsId,
      notebookId: selectedNotebookId,
      documentId: citedDocId,
      title: cleanTitle,
      content: cleanBody,
      updatedAt: nowIso(),
    })
    if (getAuthToken()) {
      try {
        await saveWorkspaceNoteApi(currentWsId, {
          title: cleanTitle,
          content: cleanBody,
          notebook_id: selectedNotebookId,
          document_id: citedDocId,
        })
      } catch {
        // Fallback giữ bản ghi chú ở local store nếu mạng/server tạm ngắt
      }
    }
    onPinnedMessage(msg.id)
    toast({
      title: "Đã lưu vào Ghi chú Studio",
      description: cleanTitle,
      tone: "success",
    })
  }

  return {
    handleCreateStudyFromMessage,
    handlePinAnswerToNote,
  }
}
