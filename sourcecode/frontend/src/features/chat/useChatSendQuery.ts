import { useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import { createConversationApi } from "@/services/api"
import { getAuthToken } from "@/services/auth-service"
import { sendChatMessageService } from "@/services/chat-service"
import { useAppStore } from "@/store/app-store"
import type {
  AIMode,
  ChatImageAttachment,
  Conversation,
  Flashcard,
  KnowledgeDocument,
  QuizQuestion,
  ReasoningMode,
  ReasoningStepTrace,
} from "@/types"
import { nowIso, uid } from "@/utils/format"
import { createStreamDeltaBatcher } from "@/utils/stream-batcher"

export function useChatSendQuery({
  currentWsId,
  conversation,
  workspaceDocuments,
  selectedNotebookId,
  attachedDocIds,
  scopedAttachedDocIds,
  attachedImage,
  reasoningMode,
  aiMode,
  localLlmModel,
  backendOnline,
  webSearchEnabled,
  confirmBeforeExternal,
  onClearComposer,
  onRenameConversation,
}: {
  currentWsId: string
  conversation: Conversation | null
  workspaceDocuments: KnowledgeDocument[]
  selectedNotebookId: string | null
  attachedDocIds: string[]
  scopedAttachedDocIds: string[]
  attachedImage: ChatImageAttachment | null
  reasoningMode: ReasoningMode
  aiMode: AIMode
  localLlmModel: string
  backendOnline: boolean
  webSearchEnabled: boolean
  confirmBeforeExternal: boolean
  onClearComposer: () => void
  onRenameConversation: (convId: string, newTitle: string) => Promise<void>
}) {
  const navigate = useNavigate()
  const createConversation = useAppStore((s) => s.createConversation)
  const appendMessage = useAppStore((s) => s.appendMessage)
  const updateMessage = useAppStore((s) => s.updateMessage)
  const upsertQuiz = useAppStore((s) => s.upsertQuiz)
  const upsertFlashcardDeck = useAppStore((s) => s.upsertFlashcardDeck)
  const setActiveCitation = useAppStore((s) => s.setActiveCitation)
  const setCitationOpen = useAppStore((s) => s.setCitationOpen)
  const toast = useAppStore((s) => s.toast)

  const [busy, setBusy] = useState(false)
  const abortRef = useRef<AbortController | null>(null)

  const handleCancelRequest = () => {
    if (abortRef.current) {
      abortRef.current.abort()
      abortRef.current = null
    }
  }

  const sendQuery = async (queryText: string, regenerateAssistantId?: string) => {
    const trimmed = queryText.trim()
    const currentImage = regenerateAssistantId ? null : attachedImage
    if ((!trimmed && !currentImage) || busy) return
    const effectiveQuery =
      trimmed || "Hãy đọc, mô tả và phân tích nội dung trong hình ảnh đính kèm."

    let activeConv = conversation
    if (!activeConv) {
      if (getAuthToken()) {
        try {
          activeConv = await createConversationApi(currentWsId, effectiveQuery.slice(0, 68))
          useAppStore.setState((s) => ({
            conversations: [activeConv!, ...s.conversations],
          }))
        } catch {
          activeConv = createConversation(currentWsId, effectiveQuery.slice(0, 68))
        }
      } else {
        activeConv = createConversation(currentWsId, effectiveQuery.slice(0, 68))
      }
      navigate(`/chat/${activeConv.id}`, { replace: true })
    }

    const mode: AIMode = aiMode
    if ((mode === "web" || mode === "hybrid") && !webSearchEnabled && confirmBeforeExternal) {
      const ok = window.confirm(
        "Chế độ Internet / Kết hợp có thể tìm kiếm thông tin bên ngoài. Bạn có muốn tiếp tục?",
      )
      if (!ok) return
    }

    const convId = activeConv.id
    const regenIdx = regenerateAssistantId
      ? activeConv.messages.findIndex((m) => m.id === regenerateAssistantId)
      : activeConv.messages.length
    const validBase = (
      regenIdx >= 0 ? activeConv.messages.slice(0, regenIdx) : activeConv.messages
    ).filter((m) => !m.error && !m.streaming && Boolean(m.content?.trim()))
    const priorMessages =
      regenerateAssistantId &&
      validBase.length > 0 &&
      validBase[validBase.length - 1].role === "user"
        ? validBase.slice(0, -1)
        : validBase
    const recentHistory = priorMessages.slice(-8).map((m) => ({
      role: m.role,
      content: m.content.slice(0, 6000),
    }))

    if (!regenerateAssistantId) {
      appendMessage(convId, {
        id: uid("msg"),
        role: "user",
        content: effectiveQuery,
        createdAt: nowIso(),
        citations: [],
        modeRequested: mode,
        imageDataUrl: currentImage?.dataUrl,
        attachedDocumentIds: scopedAttachedDocIds.length ? [...scopedAttachedDocIds] : undefined,
        notebookScopeId: selectedNotebookId,
      })
      if (activeConv.title === "Cuộc trò chuyện mới") {
        void onRenameConversation(convId, effectiveQuery.slice(0, 68))
      }
      onClearComposer()
    }

    const assistantId = regenerateAssistantId ?? uid("msg")
    if (regenerateAssistantId) {
      updateMessage(convId, assistantId, {
        content: "",
        streaming: true,
        error: undefined,
        fallbackReason: undefined,
        modeRequested: mode,
        modelId: localLlmModel,
      })
    } else {
      appendMessage(convId, {
        id: assistantId,
        role: "assistant",
        content: "",
        createdAt: nowIso(),
        citations: [],
        streaming: true,
        modeRequested: mode,
        modelId: localLlmModel,
      })
    }

    setBusy(true)
    const controller = new AbortController()
    abortRef.current = controller
    const collectedSteps: ReasoningStepTrace[] = []
    const streamBatcher = createStreamDeltaBatcher<string>((batchedPartial) => {
      updateMessage(convId, assistantId, { content: batchedPartial, streaming: true })
    }, 50)

    try {
      const { message } = await sendChatMessageService({
        conversationId: convId,
        workspaceId: currentWsId,
        notebookScopeId: selectedNotebookId,
        attachedDocumentIds: attachedDocIds,
        query: effectiveQuery,
        mode,
        reasoningMode,
        modelId: localLlmModel,
        backendOnline,
        contextDocuments: workspaceDocuments,
        history: recentHistory,
        imageBase64: currentImage?.base64,
        imageMimeType: currentImage?.mimeType,
        signal: controller.signal,
        onStreamProgress: ({ stage, stageLabel, citations: earlyCitations, reasoningStep, actionArtifact }) => {
          if (reasoningStep) collectedSteps.push(reasoningStep)
          updateMessage(convId, assistantId, {
            ...(earlyCitations ? { citations: earlyCitations } : {}),
            ...(stage ? { progressStage: stage } : {}),
            ...(stageLabel ? { progressLabel: stageLabel } : {}),
            ...(reasoningStep ? { reasoningSteps: [...collectedSteps] } : {}),
            ...(actionArtifact ? { actionArtifact } : {}),
            streaming: true,
          })
        },
        onStreamChunk: (partial) => {
          streamBatcher.push(partial)
        },
      })
      streamBatcher.flushNow()

      if (message.actionArtifact?.action_type === "create_quiz" && message.actionArtifact.quiz) {
        const qData = message.actionArtifact.quiz
        upsertQuiz({
          id: String(qData.id ?? message.actionArtifact.artifact_id ?? uid("quiz")),
          workspaceId: currentWsId,
          documentId: (qData.documentId as string | null) ?? null,
          documentName: (qData.documentName as string | null) ?? null,
          title: String(qData.title ?? message.actionArtifact.title ?? "Quiz AI"),
          difficulty: (qData.difficulty as "easy" | "medium" | "hard") || "medium",
          questions: (qData.questions as QuizQuestion[]) || [],
          answers: {},
          submitted: false,
          createdAt: nowIso(),
          attempts: [],
        })
      } else if (
        message.actionArtifact?.action_type === "create_flashcards" &&
        message.actionArtifact.deck
      ) {
        const dData = message.actionArtifact.deck
        const nowTime = nowIso()
        upsertFlashcardDeck({
          id: String(dData.id ?? message.actionArtifact.artifact_id ?? uid("deck")),
          workspaceId: currentWsId,
          documentId: (dData.documentId as string | null) ?? null,
          documentName: (dData.documentName as string | null) ?? null,
          title: String(dData.title ?? message.actionArtifact.title ?? "Flashcards AI"),
          cardStyle: (dData.cardStyle as Flashcard["cardStyle"]) || "term_definition",
          cards: (dData.cards as Flashcard[]) || [],
          createdAt: nowTime,
          updatedAt: nowTime,
        })
      }

      updateMessage(convId, assistantId, {
        ...message,
        id: assistantId,
        reasoningSteps: message.reasoningSteps?.length
          ? message.reasoningSteps
          : collectedSteps.length
            ? collectedSteps
            : undefined,
        streaming: false,
        error: undefined,
      })

      if (message.citations[0]) {
        setActiveCitation(message.citations[0].refId)
        setCitationOpen(true)
      }
    } catch (err) {
      streamBatcher.cancel()
      if (err instanceof DOMException && err.name === "AbortError") {
        updateMessage(convId, assistantId, {
          content: "*(Đã dừng tạo câu trả lời)*",
          streaming: false,
          isMock: !backendOnline,
        })
      } else {
        const errMsg = err instanceof Error ? err.message : String(err)
        updateMessage(convId, assistantId, {
          content: "",
          streaming: false,
          error: errMsg || "Không thể nhận phản hồi từ dịch vụ AI.",
        })
        toast({ title: "Lỗi khi tạo câu trả lời", description: errMsg, tone: "error" })
      }
    } finally {
      streamBatcher.cancel()
      setBusy(false)
      abortRef.current = null
    }
  }

  return { busy, sendQuery, handleCancelRequest }
}
