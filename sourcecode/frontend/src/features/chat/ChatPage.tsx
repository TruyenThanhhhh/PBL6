import { useEffect, useMemo, useRef, useState } from "react"
import { useNavigate, useParams } from "react-router-dom"
import {
  ArrowUpRight,
  BookOpen,
  Brain,
  Check,
  CheckCircle2,
  ChevronDown,
  Clock,
  Compass,
  Copy,
  Cpu,
  FileQuestion,
  FileText,
  GitCompare,
  GraduationCap,
  Layers,
  MoreHorizontal,
  PanelLeftOpen,
  PanelRightOpen,
  Pencil,
  Plus,
  Quote,
  RefreshCw,
  Search,
  Sparkles,
  StickyNote,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  Network,
  Calendar,
} from "lucide-react"
import { InlineEdit } from "@/components/common/InlineEdit"
import { ExportFormatMenu } from "@/components/common/ExportFormatMenu"
import { ConfirmDialog, NameDialog } from "@/components/common/NameDialog"
import {
  Alert,
  Button,
  DropdownMenu,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  Tooltip,
} from "@/components/ui"
import { CitationMarkdown } from "@/features/citations/CitationMarkdown"
import {
  createConversationApi,
  deleteConversationApi,
  fetchConversationMessages,
  fetchSystemStatus,
  renameConversationApi,
  saveStudyArtifactApi,
  saveWorkspaceNoteApi,
  updateHardwareProfileApi,
} from "@/services/api"
import { getAuthToken } from "@/services/auth-service"
import {
  getModeDescriptor,
  sendChatMessageService,
} from "@/services/chat-service"
import {
  generateStudyFlashcardDeckAsync,
  generateStudyMindmapAsync,
  generateStudyPlanAsync,
  generateStudyQuizAsync,
  type StudySourceContext,
} from "@/services/study-service"
import { useAppStore } from "@/store/app-store"
import { formatDate, nowIso, uid } from "@/utils/format"
import type {
  AIMode,
  ChatImageAttachment,
  ChatMessage,
  Conversation,
  Flashcard,
  HardwareProfileMode,
  QuizQuestion,
  ReasoningMode,
  ReasoningStepTrace,
} from "@/types"
import { cn } from "@/utils/cn"
import { ModeSelector } from "./ModeSelector"
import { CitationPanel } from "./CitationPanel"
import { NotebookSourcesPane } from "./NotebookSourcesPane"
import { ChatComposer } from "./ChatComposer"

function parseMessageSuggestions(rawContent: string): { mainContent: string; suggestions: string[] } {
  if (!rawContent) return { mainContent: "", suggestions: [] }
  const separator = "---GỢI Ý TIẾP THEO---"
  const idx = rawContent.indexOf(separator)
  if (idx === -1) {
    // Ẩn marker đang stream dở ở cuối nếu có (ví dụ: "\n\n---GỢI...")
    const streamTrim = rawContent.replace(/\n+---(?:G(?:Ợ(?:I(?: (?:\w*)?)?)?)?)?$/i, "")
    return { mainContent: streamTrim, suggestions: [] }
  }
  const mainContent = rawContent.slice(0, idx).trimEnd()
  const rawSuggestions = rawContent.slice(idx + separator.length).trim()
  const suggestions = rawSuggestions
    .split("\n")
    .map((line) =>
      line
        // Xóa gạch đầu dòng, số thứ tự dạng 1., 1), [1], (1), v.v.
        .replace(/^[-*•\s]*(?:\[?\d+[\]).:]\s*)?/, "")
        .trim()
    )
    .filter((line) => line.length > 3 && line.length < 150 && !line.startsWith("---"))
    .slice(0, 3)

  return { mainContent, suggestions }
}

export function ChatPage() {
  const { conversationId } = useParams()
  const navigate = useNavigate()

  const conversations = useAppStore((s) => s.conversations)
  const workspaces = useAppStore((s) => s.workspaces)
  const notebooks = useAppStore((s) => s.notebooks)
  const documents = useAppStore((s) => s.documents)
  const currentWs = useAppStore((s) => s.currentWorkspaceId)
  const createConversation = useAppStore((s) => s.createConversation)
  const renameConversation = useAppStore((s) => s.renameConversation)
  const deleteConversation = useAppStore((s) => s.deleteConversation)
  const appendMessage = useAppStore((s) => s.appendMessage)
  const updateMessage = useAppStore((s) => s.updateMessage)
  const setConversationMessages = useAppStore((s) => s.setConversationMessages)

  const saveNote = useAppStore((s) => s.saveNote)
  const notes = useAppStore((s) => s.notes)
  const deleteNote = useAppStore((s) => s.deleteNote)
  const upsertQuiz = useAppStore((s) => s.upsertQuiz)
  const upsertFlashcardDeck = useAppStore((s) => s.upsertFlashcardDeck)
  const addStudyTask = useAppStore((s) => s.addStudyTask)

  const aiMode = useAppStore((s) => s.aiMode)
  const setAiMode = useAppStore((s) => s.setAiMode)
  const citationOpen = useAppStore((s) => s.citationOpen)
  const setCitationOpen = useAppStore((s) => s.setCitationOpen)
  const setActiveCitation = useAppStore((s) => s.setActiveCitation)
  const status = useAppStore((s) => s.status)
  const setStatus = useAppStore((s) => s.setStatus)
  const toast = useAppStore((s) => s.toast)
  const webSearchEnabled = useAppStore((s) => s.webSearchEnabled)
  const confirmBeforeExternal = useAppStore((s) => s.confirmBeforeExternal)
  const localLlmModel = useAppStore((s) => s.localLlmModel)
  const updateSettings = useAppStore((s) => s.updateSettings)

  const [input, setInput] = useState("")
  const [busy, setBusy] = useState(false)
  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null)
  const [pinnedMsgIds, setPinnedMsgIds] = useState<Record<string, boolean>>({})
  const [feedbackMap, setFeedbackMap] = useState<Record<string, "up" | "down">>({})
  const [sourcesOpen, setSourcesOpen] = useState(true)
  const [rightTab, setRightTab] = useState<"citations" | "notes">("citations")
  const [switchingProfile, setSwitchingProfile] = useState(false)

  const [selectedNotebookId, setSelectedNotebookId] = useState<string | null>(null)
  const [attachedDocIds, setAttachedDocIds] = useState<string[]>([])
  const [attachedImage, setAttachedImage] = useState<ChatImageAttachment | null>(null)
  const [reasoningMode, setReasoningMode] = useState<ReasoningMode>("auto")

  const [renameTarget, setRenameTarget] = useState<Conversation | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Conversation | null>(null)
  const [fetchedConvIds, setFetchedConvIds] = useState<Record<string, boolean>>({})

  const abortRef = useRef<AbortController | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)

  const currentWorkspace = workspaces.find((w) => w.id === currentWs) ?? workspaces[0]
  const currentWsId = currentWorkspace?.id ?? "ws_default"

  const workspaceNotebooks = useMemo(
    () => notebooks.filter((n) => n.workspaceId === currentWsId),
    [notebooks, currentWsId],
  )
  const workspaceDocuments = useMemo(
    () => documents.filter((d) => d.workspaceId === currentWsId),
    [documents, currentWsId],
  )

  const workspaceNotes = useMemo(
    () => notes.filter((n) => n.workspaceId === currentWsId),
    [notes, currentWsId],
  )

  const wsConversations = useMemo(
    () => conversations.filter((c) => c.workspaceId === currentWsId),
    [conversations, currentWsId],
  )

  const conversation = useMemo(() => {
    if (conversationId) {
      return wsConversations.find((c) => c.id === conversationId) ?? null
    }
    return wsConversations[0] ?? null
  }, [wsConversations, conversationId])

  const loadingMessages = Boolean(
    conversation?.id &&
      getAuthToken() &&
      conversation.messages.length === 0 &&
      !fetchedConvIds[conversation.id],
  )

  useEffect(() => {
    const convId = conversation?.id
    if (!convId || !getAuthToken()) return
    if (fetchedConvIds[convId] || conversation.messages.length > 0) return

    let active = true
    fetchConversationMessages(convId)
      .then((msgs) => {
        if (active) {
          setConversationMessages(convId, msgs)
        }
      })
      .catch((err) => {
        console.error("Failed to load conversation messages:", err)
      })
      .finally(() => {
        if (active) {
          setFetchedConvIds((prev) => (prev[convId] ? prev : { ...prev, [convId]: true }))
        }
      })

    return () => {
      active = false
    }
  }, [conversation?.id, conversation?.messages.length, fetchedConvIds, setConversationMessages])

  useEffect(() => {
    if (conversationId) {
      const targetConv = conversations.find((c) => c.id === conversationId)
      if (targetConv && targetConv.workspaceId !== currentWsId) {
        if (wsConversations[0]) {
          navigate(`/chat/${wsConversations[0].id}`, { replace: true })
        } else {
          navigate("/chat", { replace: true })
        }
      }
    } else if (wsConversations[0]) {
      navigate(`/chat/${wsConversations[0].id}`, { replace: true })
    }
  }, [conversationId, currentWsId, conversations, wsConversations, navigate])

  const scopedAttachedDocIds = useMemo(
    () => attachedDocIds.filter((id) => workspaceDocuments.some((d) => d.id === id)),
    [attachedDocIds, workspaceDocuments],
  )

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [conversation?.messages.length, busy])

  const lastAssistant = useMemo(
    () => [...(conversation?.messages ?? [])].reverse().find((m) => m.role === "assistant"),
    [conversation?.messages],
  )

  const readyDocs = useMemo(
    () => workspaceDocuments.filter((d) => d.status === "ready"),
    [workspaceDocuments],
  )

  // Tối đa 4 suggestion cards, mỗi card có icon, tiêu đề và mô tả ngắn gọn
  const suggestionCards = useMemo(() => {
    const firstDoc = readyDocs[0] || workspaceDocuments[0]
    const secondDoc = readyDocs[1] || workspaceDocuments[1]

    if (firstDoc && secondDoc) {
      return [
        {
          icon: FileText,
          title: "Tóm tắt ý chính",
          description: `Rút trích các luận điểm cốt lõi trong ${firstDoc.fileName}.`,
          prompt: `Tóm tắt các luận điểm cốt lõi trong tài liệu "${firstDoc.fileName}" kèm trích dẫn số trang.`,
        },
        {
          icon: Layers,
          title: "Đối chiếu tài liệu",
          description: `So sánh điểm chung & khác biệt giữa 2 tài liệu.`,
          prompt: `Đối chiếu và so sánh các ý chính giữa "${firstDoc.fileName}" và "${secondDoc.fileName}".`,
        },
        {
          icon: Compass,
          title: "Thuật ngữ trọng tâm",
          description: `Giải thích các khái niệm quan trọng nhất.`,
          prompt: `Liệt kê và định nghĩa các thuật ngữ kỹ thuật trọng tâm trong kho tài liệu này.`,
        },
        {
          icon: FileQuestion,
          title: "Bộ câu hỏi ôn tập",
          description: `Tạo 5 câu hỏi kiểm tra kèm đáp án đối chiếu.`,
          prompt: `Tạo 5 câu hỏi ôn tập kèm đáp án dựa trên các tài liệu đã tải lên.`,
        },
      ]
    }

    if (firstDoc) {
      return [
        {
          icon: FileText,
          title: "Tóm tắt nội dung",
          description: `Tổng quan ý chính từ ${firstDoc.fileName}.`,
          prompt: `Tóm tắt nội dung chính trong tài liệu "${firstDoc.fileName}" kèm trích dẫn.`,
        },
        {
          icon: Compass,
          title: "Phân tích phát hiện",
          description: `Các kết luận quan trọng nhất được nêu trong tài liệu.`,
          prompt: `Những kết luận hoặc phương pháp quan trọng nhất trong "${firstDoc.fileName}" là gì?`,
        },
        {
          icon: Search,
          title: "Định nghĩa khái niệm",
          description: `Tra cứu các thuật ngữ chuyên ngành có trong tệp.`,
          prompt: `Giải thích các thuật ngữ chuyên ngành xuất hiện trong "${firstDoc.fileName}".`,
        },
        {
          icon: FileQuestion,
          title: "Câu hỏi kiểm tra",
          description: `Đặt câu hỏi trắc nghiệm tự ôn tập.`,
          prompt: `Đặt 5 câu hỏi ôn tập từ nội dung của "${firstDoc.fileName}".`,
        },
      ]
    }

    return [
      {
        icon: Compass,
        title: "Tổng quan chủ đề",
        description: "Khái quát các kiến thức nền tảng trong không gian.",
        prompt: `Tóm tắt các kiến thức nền tảng trong không gian làm việc này.`,
      },
      {
        icon: Layers,
        title: "Kiến trúc Hybrid RAG",
        description: "Dense vector, BM25 và Reciprocal Rank Fusion.",
        prompt: "Phân tích sự kết hợp giữa Dense Search, BM25 và RRF trong truy xuất tri thức.",
      },
      {
        icon: Quote,
        title: "Kiểm chứng trích dẫn",
        description: "Đối chiếu câu trả lời với từng chunk và trang.",
        prompt: "Làm thế nào để kiểm chứng câu trả lời AI thông qua Citation trích dẫn?",
      },
      {
        icon: FileQuestion,
        title: "Lộ trình ôn tập",
        description: "Gợi ý kế hoạch đọc hiểu tài liệu hiệu quả.",
        prompt: "Gợi ý kế hoạch đọc hiểu và ghi chú cho chủ đề nghiên cứu hiện tại.",
      },
    ]
  }, [readyDocs, workspaceDocuments])

  const handleModeChange = (nextMode: AIMode) => {
    setAiMode(nextMode)
    const desc = getModeDescriptor(nextMode)
    toast({
      title: `Chế độ truy xuất: ${desc.label}`,
      description: desc.shortHint,
      tone: "info",
    })
  }

  const handleModelChange = (nextModel: string) => {
    updateSettings({ localLlmModel: nextModel })
    toast({
      title: "Đã đổi mô hình trả lời",
      tone: "info",
    })
  }

  const handleCreateConversation = async () => {
    if (getAuthToken()) {
      try {
        const created = await createConversationApi(currentWsId, "Cuộc trò chuyện mới")
        useAppStore.setState((s) => ({
          conversations: [created, ...s.conversations],
        }))
        navigate(`/chat/${created.id}`)
        return
      } catch (err) {
        console.error("Create conversation API error:", err)
      }
    }
    const created = createConversation(currentWsId, "Cuộc trò chuyện mới")
    navigate(`/chat/${created.id}`)
  }

  const handleRenameConversation = async (convId: string, newTitle: string) => {
    renameConversation(convId, newTitle)
    if (getAuthToken()) {
      try {
        await renameConversationApi(convId, newTitle)
      } catch (err) {
        console.error("Rename conversation API error:", err)
      }
    }
  }

  const handleConfirmDeleteConversation = async () => {
    if (!deleteTarget) return
    const targetId = deleteTarget.id
    if (getAuthToken()) {
      try {
        await deleteConversationApi(targetId)
      } catch (err) {
        console.error("Delete conversation API error:", err)
      }
    }
    deleteConversation(targetId)
    setDeleteTarget(null)
    toast({ title: "Đã xóa cuộc trò chuyện", description: deleteTarget.title, tone: "info" })
    if (conversation?.id === targetId) {
      const remaining = wsConversations.filter((c) => c.id !== targetId)
      if (remaining[0]) {
        navigate(`/chat/${remaining[0].id}`)
      } else {
        navigate("/chat")
      }
    }
  }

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
    const validBase = (regenIdx >= 0 ? activeConv.messages.slice(0, regenIdx) : activeConv.messages).filter(
      (m) => !m.error && !m.streaming && Boolean(m.content?.trim()),
    )
    const priorMessages =
      regenerateAssistantId && validBase.length > 0 && validBase[validBase.length - 1].role === "user"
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
        void handleRenameConversation(convId, effectiveQuery.slice(0, 68))
      }
      setInput("")
      setAttachedImage(null)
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
        backendOnline: status.backendOnline,
        contextDocuments: workspaceDocuments,
        history: recentHistory,
        imageBase64: currentImage?.base64,
        imageMimeType: currentImage?.mimeType,
        signal: controller.signal,
        onStreamProgress: ({ stage, stageLabel, citations: earlyCitations, reasoningStep, actionArtifact }) => {
          if (reasoningStep) {
            collectedSteps.push(reasoningStep)
          }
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
          updateMessage(convId, assistantId, {
            content: partial,
            streaming: true,
          })
        },
      })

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
        reasoningSteps:
          message.reasoningSteps?.length ? message.reasoningSteps : collectedSteps.length ? collectedSteps : undefined,
        streaming: false,
        error: undefined,
      })

      if (message.citations[0]) {
        setRightTab("citations")
        setActiveCitation(message.citations[0].refId)
        setCitationOpen(true)
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        updateMessage(convId, assistantId, {
          content: "*(Đã dừng tạo câu trả lời)*",
          streaming: false,
          isMock: !status.backendOnline,
        })
      } else {
        const errMsg = err instanceof Error ? err.message : String(err)
        updateMessage(convId, assistantId, {
          content: "",
          streaming: false,
          error: errMsg || "Không thể nhận phản hồi từ dịch vụ AI.",
        })
        toast({
          title: "Lỗi khi tạo câu trả lời",
          description: errMsg,
          tone: "error",
        })
      }
    } finally {
      setBusy(false)
      abortRef.current = null
    }
  }

  const findPrecedingUserPrompt = (assistantMsgId: string): string | null => {
    if (!conversation) return null
    const idx = conversation.messages.findIndex((m) => m.id === assistantMsgId)
    if (idx <= 0) {
      const lastUser = [...conversation.messages].reverse().find((m) => m.role === "user")
      return lastUser?.content ?? null
    }
    for (let i = idx - 1; i >= 0; i -= 1) {
      if (conversation.messages[i].role === "user") {
        return conversation.messages[i].content
      }
    }
    return null
  }

  const handleCopyMessage = async (msg: ChatMessage) => {
    if (!msg.content) return
    const { mainContent } = parseMessageSuggestions(msg.content)
    try {
      await navigator.clipboard.writeText(mainContent || msg.content)
      setCopiedMsgId(msg.id)
      window.setTimeout(() => setCopiedMsgId(null), 1800)
      toast({ title: "Đã sao chép câu trả lời", tone: "success" })
    } catch {
      toast({ title: "Không thể sao chép tự động", tone: "warning" })
    }
  }

  const handleFeedback = (msgId: string, vote: "up" | "down") => {
    setFeedbackMap((prev) => ({ ...prev, [msgId]: vote }))
    toast({
      title: vote === "up" ? "Cảm ơn phản hồi của bạn" : "Đã ghi nhận phản hồi",
      tone: "info",
    })
  }

  const handleCreateStudyFromMessage = async (
    msg: ChatMessage,
    kind: "summary" | "quiz" | "flashcards" | "mindmap" | "plan",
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
      toast({
        title: "Đã lưu vào Học liệu",
        tone: "success",
      })
      navigate("/study?tab=notes")
      return
    }

    if (kind === "quiz") {
      toast({
        title: "AI đang soạn bộ câu hỏi Quiz...",
        tone: "info",
      })
      try {
        const quiz = await generateStudyQuizAsync(ctx, "medium", 5, promptTitle.slice(0, 50))
        upsertQuiz({
          ...quiz,
          title: `Quiz: ${promptTitle.slice(0, 40)}`,
        })
        toast({
          title: "Đã tạo bộ câu hỏi Quiz AI thành công",
          tone: "success",
        })
        navigate("/study?tab=quiz")
      } catch {
        toast({
          title: "Không thể tạo Quiz lúc này",
          tone: "error",
        })
      }
      return
    }

    if (kind === "flashcards") {
      toast({
        title: "AI đang tạo bộ Flashcards...",
        tone: "info",
      })
      try {
        const deck = await generateStudyFlashcardDeckAsync(ctx, 10, promptTitle.slice(0, 50))
        let savedDeck = deck
        if (getAuthToken() && status.backendOnline) {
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
        toast({
          title: "Không thể tạo Flashcards lúc này",
          tone: "error",
        })
      }
      return
    }

    if (kind === "mindmap") {
      toast({
        title: "AI đang kiến tạo Sơ đồ tư duy...",
        tone: "info",
      })
      try {
        await generateStudyMindmapAsync(ctx, promptTitle.slice(0, 50))
        toast({
          title: "Đã tạo Sơ đồ tư duy AI thành công",
          tone: "success",
        })
        navigate("/study?tab=mindmap")
      } catch {
        toast({
          title: "Không thể tạo Mindmap lúc này",
          tone: "error",
        })
      }
      return
    }

    if (kind === "plan") {
      toast({
        title: "AI đang thiết kế Lộ trình học tập...",
        tone: "info",
      })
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
        toast({
          title: "Không thể tạo lộ trình học tập lúc này",
          tone: "error",
        })
      }
      return
    }
  }

  const toggleAttachDoc = (docId: string) => {
    setAttachedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId],
    )
  }

  const handlePinAnswerToNote = async (msg: ChatMessage) => {
    const { mainContent } = parseMessageSuggestions(msg.content)
    const cleanBody = (mainContent || msg.content || "").trim()
    if (!cleanBody) return
    const promptTitle = findPrecedingUserPrompt(msg.id) || conversation?.title || "Ghi chú AI"
    const cleanTitle = promptTitle.length > 64 ? `${promptTitle.slice(0, 61)}...` : promptTitle
    const citedDocId = msg.citations[0]?.documentId ?? scopedAttachedDocIds[0] ?? null
    const localNote = {
      id: uid("note"),
      workspaceId: currentWsId,
      notebookId: selectedNotebookId,
      documentId: citedDocId,
      title: cleanTitle,
      content: cleanBody,
      updatedAt: nowIso(),
    }
    saveNote(localNote)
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
    setPinnedMsgIds((prev) => ({ ...prev, [msg.id]: true }))
    setRightTab("notes")
    setCitationOpen(true)
    toast({
      title: "Đã lưu vào Ghi chú Studio",
      description: cleanTitle,
      tone: "success",
    })
  }

  const handleSwitchHardwareProfile = async (mode: HardwareProfileMode) => {
    if (switchingProfile) return
    setSwitchingProfile(true)
    try {
      const res = await updateHardwareProfileApi(mode)
      const fresh = await fetchSystemStatus().catch(() => null)
      if (fresh) {
        setStatus(fresh)
      } else if (res.hardwareProfile) {
        setStatus({ ...status, hardwareProfile: res.hardwareProfile })
      }
      toast({
        title: `Đã chuyển cấu hình: ${res.hardwareProfile?.activeLabel || mode}`,
        description: res.message,
        tone: "success",
      })
    } catch {
      toast({
        title: "Không thể đổi cấu hình hiệu năng lúc này",
        tone: "error",
      })
    } finally {
      setSwitchingProfile(false)
    }
  }

  const activeProfileId = status.hardwareProfile?.activeId ?? "balanced"
  const activeProfileBadge =
    activeProfileId === "eco"
      ? "Eco · Máy yếu"
      : activeProfileId === "performance"
        ? "Hiệu năng cao"
        : "Cân bằng"

  const citationCount = lastAssistant?.citations.length ?? 0

  return (
    <div className="relative flex h-full w-full min-w-0 overflow-hidden bg-white">
      {/* =====================================================================
          PANE TRÁI: NGUỒN TRI THỨC & SOURCE GUIDE (CHUẨN NOTEBOOKLM)
      ===================================================================== */}
      {sourcesOpen ? (
        <>
          <div className="hidden h-full w-[250px] shrink-0 lg:flex">
            <NotebookSourcesPane
              workspaceId={currentWsId}
              notebookId={selectedNotebookId}
              documents={workspaceDocuments}
              attachedDocIds={scopedAttachedDocIds}
              onToggleDoc={toggleAttachDoc}
              onSelectAllDocs={() => setAttachedDocIds(workspaceDocuments.map((d) => d.id))}
              onClearDocs={() => setAttachedDocIds([])}
              onAskQuestion={(q) => void sendQuery(q)}
              onClose={() => setSourcesOpen(false)}
              busy={busy}
            />
          </div>

          <div className="fixed inset-0 z-40 flex justify-start lg:hidden">
            <div className="relative z-10 h-full w-72 max-w-[85vw] bg-[#F7FAF9] shadow-xl">
              <NotebookSourcesPane
                workspaceId={currentWsId}
                notebookId={selectedNotebookId}
                documents={workspaceDocuments}
                attachedDocIds={scopedAttachedDocIds}
                onToggleDoc={toggleAttachDoc}
                onSelectAllDocs={() => setAttachedDocIds(workspaceDocuments.map((d) => d.id))}
                onClearDocs={() => setAttachedDocIds([])}
                onAskQuestion={(q) => {
                  setSourcesOpen(false)
                  void sendQuery(q)
                }}
                onClose={() => setSourcesOpen(false)}
                busy={busy}
              />
            </div>
            <button
              type="button"
              aria-label="Đóng cột nguồn"
              className="fixed inset-0 bg-[#172B29]/30"
              onClick={() => setSourcesOpen(false)}
            />
          </div>
        </>
      ) : (
        <aside className="hidden h-full w-9 shrink-0 flex-col items-center border-r border-[#DCE7E4] bg-[#F7FAF9] py-2.5 lg:flex">
          <Tooltip content="Mở cột Nguồn tri thức" side="right">
            <button
              type="button"
              onClick={() => setSourcesOpen(true)}
              className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#DCE7E4] bg-white text-[#172B29] transition-colors hover:border-[#087F73] hover:text-[#087F73]"
              aria-label="Mở rộng Nguồn tri thức"
            >
              <PanelLeftOpen className="h-3.5 w-3.5" />
            </button>
          </Tooltip>
        </aside>
      )}

      {/* =====================================================================
          PANE GIỮA: HỘI THOẠI TRÍCH DẪN CHUẨN XÁC (GROUNDED CHAT)
      ===================================================================== */}
      <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden bg-white">
        {/* Header phiên hội thoại: gọn gàng, tinh tế */}
        <header className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-[#DCE7E4] bg-white px-3 md:px-5">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            {!sourcesOpen ? (
              <Tooltip content="Mở danh sách Nguồn tri thức" side="bottom">
                <button
                  type="button"
                  onClick={() => setSourcesOpen(true)}
                  className="inline-flex h-7 items-center gap-1 rounded-md border border-[#DCE7E4] bg-[#F7FAF9] px-2 text-[11px] font-medium text-[#172B29] hover:border-[#087F73] hover:text-[#087F73]"
                >
                  <PanelLeftOpen className="h-3 w-3" />
                  <span>Nguồn ({workspaceDocuments.length})</span>
                </button>
              </Tooltip>
            ) : (
              <button
                type="button"
                onClick={() => setSourcesOpen(true)}
                className="inline-flex h-7 items-center gap-1 rounded-md border border-[#DCE7E4] bg-[#F7FAF9] px-2 text-[11px] font-medium text-[#172B29] lg:hidden"
              >
                <PanelLeftOpen className="h-3 w-3" />
                <span>Nguồn ({workspaceDocuments.length})</span>
              </button>
            )}

            {conversation ? (
              <div className="min-w-0 max-w-md flex-1">
                <InlineEdit
                  value={conversation.title}
                  ariaLabel="Tiêu đề cuộc trò chuyện"
                  validate={(next) => (!next.trim() ? "Tiêu đề không được để trống." : null)}
                  onSave={(next) => {
                    void handleRenameConversation(conversation.id, next)
                    toast({ title: "Đã đổi tên hội thoại", tone: "success" })
                  }}
                  className="truncate text-xs font-semibold text-[#172B29]"
                />
              </div>
            ) : (
              <span className="truncate text-xs font-semibold text-[#172B29]">
                Hỏi đáp AI
              </span>
            )}
          </div>

          <div className="flex items-center gap-1.5">
            {status.backendOnline ? (
              <DropdownMenu
                align="end"
                trigger={
                  <button
                    type="button"
                    disabled={switchingProfile}
                    title="Tối ưu hiệu năng cho máy yếu / cân bằng / hiệu năng cao"
                    className={cn(
                      "hidden h-7 items-center gap-1 rounded-md border px-2 text-[11px] font-medium transition-colors sm:inline-flex",
                      activeProfileId === "eco"
                        ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                        : "border-[#DCE7E4] bg-[#F7FAF9] text-[#172B29] hover:border-[#087F73]",
                    )}
                  >
                    <Cpu className="h-3 w-3 text-[#087F73]" />
                    <span>{activeProfileBadge}</span>
                    <ChevronDown className="h-2.5 w-2.5 text-[#647C79]" />
                  </button>
                }
              >
                <DropdownMenuLabel>Tối ưu phần cứng cục bộ</DropdownMenuLabel>
                <DropdownMenuItem
                  icon={<Check className={cn("h-3.5 w-3.5", (status.hardwareProfile?.selectedMode ?? "auto") === "auto" ? "text-[#087F73]" : "opacity-0")} />}
                  onClick={() => void handleSwitchHardwareProfile("auto")}
                >
                  Tự động nhận diện máy
                </DropdownMenuItem>
                <DropdownMenuItem
                  icon={<Check className={cn("h-3.5 w-3.5", status.hardwareProfile?.selectedMode === "eco" ? "text-[#087F73]" : "opacity-0")} />}
                  onClick={() => void handleSwitchHardwareProfile("eco")}
                >
                  Eco · Máy yếu / RAM ít (Siêu nhanh)
                </DropdownMenuItem>
                <DropdownMenuItem
                  icon={<Check className={cn("h-3.5 w-3.5", status.hardwareProfile?.selectedMode === "balanced" ? "text-[#087F73]" : "opacity-0")} />}
                  onClick={() => void handleSwitchHardwareProfile("balanced")}
                >
                  Cân bằng (Laptop phổ thông)
                </DropdownMenuItem>
                <DropdownMenuItem
                  icon={<Check className={cn("h-3.5 w-3.5", status.hardwareProfile?.selectedMode === "performance" ? "text-[#087F73]" : "opacity-0")} />}
                  onClick={() => void handleSwitchHardwareProfile("performance")}
                >
                  Hiệu năng cao (GPU / nhiều RAM)
                </DropdownMenuItem>
              </DropdownMenu>
            ) : null}

            <ModeSelector value={aiMode} onChange={handleModeChange} />

            <Tooltip
              content={citationOpen ? "Ẩn bảng Trích dẫn & Studio" : "Mở Trích dẫn & Ghi chú"}
              side="bottom"
            >
              <button
                type="button"
                onClick={() => setCitationOpen(!citationOpen)}
                className={cn(
                  "inline-flex h-7 items-center gap-1.5 rounded-md border px-2 text-xs font-medium transition-colors",
                  citationOpen
                    ? "border-[#087F73] bg-[#087F73] text-white"
                    : "border-[#DCE7E4] bg-white text-[#172B29] hover:border-[#087F73]",
                )}
                aria-label="Đóng/mở Context Panel"
              >
                <PanelRightOpen className="h-3 w-3" />
                <span className="hidden sm:inline text-[11px]">
                  {citationCount > 0 ? `Bằng chứng (${citationCount})` : `Studio (${workspaceNotes.length})`}
                </span>
              </button>
            </Tooltip>

            {conversation ? (
              <DropdownMenu
                align="end"
                trigger={
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 text-[#647C79] hover:bg-[#F1F6F5] hover:text-[#172B29]"
                    aria-label="Tùy chọn hội thoại"
                  >
                    <MoreHorizontal className="h-3.5 w-3.5" />
                  </Button>
                }
              >
                <DropdownMenuItem
                  icon={<Plus className="h-3.5 w-3.5" />}
                  onClick={handleCreateConversation}
                >
                  Hội thoại mới
                </DropdownMenuItem>
                <DropdownMenuItem
                  icon={<Pencil className="h-3.5 w-3.5" />}
                  onClick={() => setRenameTarget(conversation)}
                >
                  Đổi tên hội thoại
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  tone="danger"
                  icon={<Trash2 className="h-3.5 w-3.5" />}
                  onClick={() => setDeleteTarget(conversation)}
                >
                  Xóa cuộc trò chuyện
                </DropdownMenuItem>
              </DropdownMenu>
            ) : null}
          </div>
        </header>

        {/* Vùng nội dung Chat: Tối ưu chiều cao, ưu tiên diện tích cho câu trả lời */}
        <div className="min-h-0 flex-1 overflow-y-auto bg-white px-4 py-4 md:px-8">
          <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col">
            {loadingMessages ? (
              <div className="my-auto flex flex-col items-center justify-center py-12 text-center">
                <div className="flex items-center gap-2 text-xs text-[#647C79]">
                  <span className="h-2 w-2 animate-ping rounded-full bg-[#087F73]" />
                  <span>Đang tải lịch sử trò chuyện...</span>
                </div>
              </div>
            ) : !conversation || conversation.messages.length === 0 ? (
              /* EMPTY STATE NGẮN GỌN THEO YÊU CẦU:
                 - Không có tiêu đề workspace quá lớn ở giữa màn hình
                 - Tiêu đề ngắn gọn: "Bạn muốn tìm hiểu điều gì?"
                 - Mô tả ngắn về số lượng tài liệu
                 - Tối đa 4 suggestion cards nhỏ gọn (icon + title + description) */
              <div className="my-auto flex flex-col items-center justify-center py-6 text-center">
                <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-xl bg-[#087F73] text-white shadow-2xs">
                  <Sparkles className="h-4.5 w-4.5" />
                </div>

                <h2 className="text-xl font-bold tracking-tight text-[#172B29] sm:text-2xl">
                  Bạn muốn tìm hiểu điều gì?
                </h2>

                {/* 4 Suggestion Cards nhỏ gọn: chỉ giữ lại dòng mô tả chính các câu hỏi nhanh */}
                <div className="mt-6 grid w-full max-w-xl grid-cols-1 gap-2.5 sm:grid-cols-2 text-left">
                  {suggestionCards.map((item) => (
                    <button
                      key={item.title}
                      type="button"
                      onClick={() => void sendQuery(item.prompt)}
                      className="group flex items-center justify-between gap-2.5 rounded-xl border border-[#DCE7E4] bg-[#F1F6F5] px-3.5 py-3 transition-all hover:border-[#087F73] hover:bg-white shadow-2xs"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="flex h-6.5 w-6.5 shrink-0 items-center justify-center rounded-lg bg-white text-[#087F73] border border-[#DCE7E4] group-hover:border-[#087F73]">
                          <item.icon className="h-3.5 w-3.5" />
                        </div>
                        <span className="text-xs font-semibold text-[#172B29] group-hover:text-[#087F73] truncate">
                          {item.title}
                        </span>
                      </div>
                      <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-[#647C79] transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-[#087F73]" />
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              /* KHI CÓ HỘI THOẠI: ƯU TIÊN DIỆN TÍCH CHO NỘI DUNG CÂU TRẢ LỜI */
              <div className="space-y-6 pb-4">
                {conversation.messages.map((m) => {
                  const isUser = m.role === "user"
                  const { mainContent, suggestions } = isUser
                    ? { mainContent: m.content, suggestions: [] }
                    : parseMessageSuggestions(m.content)
                  const attachedDocsForMsg = documents.filter((d) =>
                    m.attachedDocumentIds?.includes(d.id),
                  )
                  const scopeNb = notebooks.find((n) => n.id === m.notebookScopeId)
                  const vote = feedbackMap[m.id]

                  return (
                    <article
                      key={m.id}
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
                          <span className="text-[10.5px] text-[#647C79]">
                            {formatDate(m.createdAt)}
                          </span>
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
                          {m.imageDataUrl ? (
                            <img
                              src={m.imageDataUrl}
                              alt="Ảnh đính kèm"
                              className="max-h-56 w-auto rounded-lg border border-[#DCE7E4] bg-white object-contain"
                            />
                          ) : null}
                          <p className="whitespace-pre-wrap text-[13.5px] leading-relaxed text-[#172B29]">
                            {m.content}
                          </p>
                        </div>
                      ) : m.error ? (
                        <div className="space-y-2.5">
                          <Alert
                            tone="error"
                            title="Không thể tạo câu trả lời"
                            description={m.error}
                          />
                          <Button
                            variant="outline"
                            size="sm"
                            leftIcon={<RefreshCw className="h-3 w-3" />}
                            disabled={busy}
                            onClick={() => {
                              const prompt = findPrecedingUserPrompt(m.id)
                              if (prompt) void sendQuery(prompt, m.id)
                            }}
                          >
                            Thử lại
                          </Button>
                        </div>
                      ) : m.streaming && !m.content ? (
                        <div className="space-y-2 py-1.5" aria-live="polite">
                          <div className="flex items-center gap-2 text-xs text-[#647C79]">
                            <span className="h-1.5 w-1.5 animate-ping rounded-full bg-[#087F73]" />
                            <span>{m.progressLabel || "Đang tìm thông tin trong tài liệu..."}</span>
                          </div>
                          {m.reasoningSteps && m.reasoningSteps.length > 0 ? (
                            <div className="space-y-1 rounded-lg border border-[#DCE7E4] bg-[#F1F6F5]/70 px-3 py-2 text-[11px] text-[#172B29]">
                              {m.reasoningSteps.map((st) => (
                                <div key={st.step} className="flex items-start gap-1.5">
                                  <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-[#087F73]" />
                                  <span>
                                    <strong>Bước {st.step} ({st.title}):</strong> {st.detail}
                                  </span>
                                </div>
                              ))}
                            </div>
                          ) : null}
                          {m.citations.length > 0 ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              {m.citations.slice(0, 4).map((c) => (
                                <button
                                  key={c.refId}
                                  type="button"
                                  onClick={() => {
                                    setRightTab("citations")
                                    setActiveCitation(c.refId)
                                    setCitationOpen(true)
                                  }}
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
                          {/* Hiển thị luồng suy luận & kết quả kiểm chứng nếu có */}
                          {!isUser &&
                          ((m.reasoningSteps && m.reasoningSteps.length > 0) ||
                            (m.actionArtifact?.reasoning_steps &&
                              m.actionArtifact.reasoning_steps.length > 0)) ? (
                            <details className="rounded-lg border border-[#DCE7E4] bg-[#F1F6F5]/60 px-3 py-2 text-xs">
                              <summary className="flex cursor-pointer items-center justify-between font-medium text-[#087F73] select-none">
                                <span className="flex items-center gap-1.5">
                                  <Brain className="h-3.5 w-3.5" />
                                  <span>
                                    Quá trình AI tự suy luận (
                                    {(m.actionArtifact?.reasoning_steps ?? m.reasoningSteps ?? []).length} bước)
                                  </span>
                                  {m.actionArtifact?.sandbox?.ok ? (
                                    <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
                                      Đã kiểm chứng Python Sandbox
                                    </span>
                                  ) : null}
                                </span>
                                <ChevronDown className="h-3.5 w-3.5 text-[#647C79]" />
                              </summary>
                              <div className="mt-2 space-y-1.5 border-t border-[#DCE7E4]/70 pt-2 text-[11.5px] text-[#172B29]">
                                {(m.actionArtifact?.reasoning_steps ?? m.reasoningSteps ?? []).map((st) => (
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
                                {m.actionArtifact?.sandbox?.ok ? (
                                  <div className="mt-1.5 rounded border border-emerald-200 bg-white px-2.5 py-1.5 font-mono text-[11px]">
                                    <div className="font-sans text-[10.5px] font-semibold text-emerald-700">
                                      Chi tiết kiểm chứng tính toán / điều kiện:
                                    </div>
                                    {m.actionArtifact.sandbox.steps.map((sb, sIdx) => (
                                      <div key={sIdx}>
                                        {sb.expr} → <strong>{String(sb.value)}</strong>
                                      </div>
                                    ))}
                                  </div>
                                ) : null}
                              </div>
                            </details>
                          ) : null}

                          <CitationMarkdown content={mainContent} citationCount={m.citations?.length ?? 0} />

                          {/* Action Card thực thi trực tiếp cho Học liệu / Văn bản / Đối chiếu */}
                          {!isUser && m.actionArtifact && !m.streaming ? (
                            <>
                              {["create_quiz", "create_flashcards", "create_mindmap", "create_plan"].includes(
                                m.actionArtifact.action_type,
                              ) ? (
                                <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#087F73]/30 bg-[#F1F6F5] px-3.5 py-2.5">
                                  <div className="min-w-0">
                                    <div className="flex items-center gap-1.5 text-xs font-semibold text-[#087F73]">
                                      <GraduationCap className="h-4 w-4 shrink-0" />
                                      <span className="truncate">{m.actionArtifact.title || "Học liệu AI"}</span>
                                    </div>
                                    {m.actionArtifact.summary ? (
                                      <div className="mt-0.5 text-[11px] text-[#647C79]">
                                        {m.actionArtifact.summary}
                                      </div>
                                    ) : null}
                                  </div>
                                  <Button
                                    size="sm"
                                    leftIcon={<ArrowUpRight className="h-3.5 w-3.5" />}
                                    onClick={() =>
                                      navigate(`/study?tab=${m.actionArtifact?.study_tab ?? "quiz"}`)
                                    }
                                  >
                                    Mở Học liệu ngay
                                  </Button>
                                </div>
                              ) : null}

                              {m.actionArtifact.action_type === "compose_document" &&
                              m.actionArtifact.markdown ? (
                                <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-[#087F73]/30 bg-[#F1F6F5] px-3.5 py-2.5">
                                  <div className="min-w-0">
                                    <div className="flex items-center gap-1.5 text-xs font-semibold text-[#172B29]">
                                      <FileText className="h-4 w-4 shrink-0 text-[#087F73]" />
                                      <span className="truncate">
                                        {m.actionArtifact.title || "Văn bản đã soạn thảo"}
                                      </span>
                                    </div>
                                    <div className="mt-0.5 text-[11px] text-[#647C79]">
                                      {m.actionArtifact.summary || "Xuất trực tiếp ra Word (.docx), PDF hoặc Markdown."}
                                    </div>
                                  </div>
                                  <div className="flex items-center gap-2">
                                    <Button
                                      variant="outline"
                                      size="sm"
                                      onClick={() => {
                                        saveNote({
                                          id: uid("note"),
                                          workspaceId: currentWsId,
                                          notebookId: selectedNotebookId,
                                          documentId: attachedDocIds[0] ?? null,
                                          title: m.actionArtifact?.title || "Văn bản từ Chat AI",
                                          content: m.actionArtifact?.markdown || mainContent,
                                          updatedAt: nowIso(),
                                        })
                                        toast({ title: "Đã lưu văn bản vào Ghi chú Học liệu", tone: "success" })
                                      }}
                                    >
                                      Lưu vào Ghi chú
                                    </Button>
                                    <ExportFormatMenu
                                      title={m.actionArtifact.title || "Van_ban_AI"}
                                      content={m.actionArtifact.markdown}
                                      label="Xuất tệp"
                                      size="sm"
                                      variant="default"
                                    />
                                  </div>
                                </div>
                              ) : null}

                              {m.actionArtifact.action_type === "version_diff" &&
                              m.actionArtifact.markdown ? (
                                <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-[#DCE7E4] bg-[#F1F6F5] px-3.5 py-2.5">
                                  <div className="min-w-0">
                                    <div className="flex items-center gap-1.5 text-xs font-semibold text-[#172B29]">
                                      <GitCompare className="h-4 w-4 shrink-0 text-[#087F73]" />
                                      <span className="truncate">{m.actionArtifact.title}</span>
                                    </div>
                                    <div className="mt-0.5 text-[11px] text-[#647C79]">
                                      Tương đồng: {m.actionArtifact.similarity_percent ?? 100}% · Phát hiện{" "}
                                      {m.actionArtifact.total_changes ?? 0} điểm khác biệt
                                    </div>
                                  </div>
                                  <ExportFormatMenu
                                    title={m.actionArtifact.title || "Doi_chieu_phien_ban"}
                                    content={m.actionArtifact.markdown}
                                    label="Xuất báo cáo đối chiếu"
                                    size="sm"
                                  />
                                </div>
                              ) : null}
                            </>
                          ) : null}
                        </div>
                      )}

                      {/* Gợi ý câu hỏi tiếp theo chuẩn NotebookLM */}
                      {!isUser && suggestions.length > 0 && !m.streaming ? (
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
                                onClick={() => void sendQuery(sug)}
                                className="group inline-flex items-center gap-1.5 rounded-full border border-[#DCE7E4] bg-white px-3 py-1.5 text-left text-xs text-[#172B29] shadow-xs transition hover:border-[#087F73] hover:bg-[#F1F6F5] hover:text-[#087F73] disabled:opacity-50"
                              >
                                <span>{sug}</span>
                                <ArrowUpRight className="h-3 w-3 text-[#647C79] transition group-hover:text-[#087F73]" />
                              </button>
                            ))}
                          </div>
                        </div>
                      ) : null}

                      {/* Thanh công cụ dưới mỗi câu trả lời AI */}
                      {!isUser && !m.streaming && !m.error ? (
                        <div className="mt-3 pt-1">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-1">
                              <button
                                type="button"
                                onClick={() => void handlePinAnswerToNote(m)}
                                className={cn(
                                  "inline-flex h-6.5 items-center gap-1 rounded border px-2 text-xs font-medium transition-colors",
                                  pinnedMsgIds[m.id]
                                    ? "border-[#087F73]/40 bg-[#E8F4F2] text-[#087F73]"
                                    : "border-[#DCE7E4] bg-white text-[#172B29] hover:border-[#087F73] hover:text-[#087F73]",
                                )}
                              >
                                {pinnedMsgIds[m.id] ? (
                                  <Check className="h-3 w-3" />
                                ) : (
                                  <StickyNote className="h-3 w-3 text-[#087F73]" />
                                )}
                                <span className="text-[11px]">
                                  {pinnedMsgIds[m.id] ? "Đã lưu Studio" : "Lưu ghi chú"}
                                </span>
                              </button>

                              <button
                                type="button"
                                onClick={() => void handleCopyMessage(m)}
                                className="inline-flex h-6.5 items-center gap-1 rounded px-1.5 text-xs text-[#647C79] transition-colors hover:bg-[#F1F6F5] hover:text-[#172B29]"
                              >
                                {copiedMsgId === m.id ? (
                                  <Check className="h-3 w-3 text-[#087F73]" />
                                ) : (
                                  <Copy className="h-3 w-3" />
                                )}
                                <span className="text-[11px]">{copiedMsgId === m.id ? "Đã chép" : "Copy"}</span>
                              </button>

                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => {
                                  const prompt = findPrecedingUserPrompt(m.id)
                                  if (prompt) void sendQuery(prompt, m.id)
                                }}
                                className="inline-flex h-6.5 items-center gap-1 rounded px-1.5 text-xs text-[#647C79] transition-colors hover:bg-[#F1F6F5] hover:text-[#172B29] disabled:opacity-40"
                              >
                                <RefreshCw className="h-3 w-3" />
                                <span className="text-[11px]">Tạo lại</span>
                              </button>

                              <div className="mx-1 h-3 w-px bg-[#DCE7E4]" />

                              <Tooltip content="Hữu ích" side="bottom">
                                <button
                                  type="button"
                                  onClick={() => handleFeedback(m.id, "up")}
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
                                  onClick={() => handleFeedback(m.id, "down")}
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

                              {m.modelId || m.latencySeconds != null ? (
                                <span className="ml-1 hidden items-center gap-1 rounded-md bg-[#F1F6F5] px-2 py-0.5 text-[10.5px] text-[#647C79] sm:inline-flex">
                                  <Clock className="h-2.5 w-2.5" />
                                  <span>
                                    {[
                                      m.modelId && m.modelId !== "auto" ? m.modelId : null,
                                      m.latencySeconds != null ? `${m.latencySeconds.toFixed(1)}s` : null,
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
                                onClick={() => handleCreateStudyFromMessage(m, "summary")}
                              >
                                Lưu Tóm tắt / Ghi chú
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                icon={<Sparkles className="h-3.5 w-3.5" />}
                                onClick={() => handleCreateStudyFromMessage(m, "quiz")}
                              >
                                Tạo Quiz trắc nghiệm
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                icon={<Layers className="h-3.5 w-3.5" />}
                                onClick={() => handleCreateStudyFromMessage(m, "flashcards")}
                              >
                                Tạo thẻ nhớ Flashcards
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                icon={<Network className="h-3.5 w-3.5" />}
                                onClick={() => handleCreateStudyFromMessage(m, "mindmap")}
                              >
                                Tạo Sơ đồ tư duy (Mindmap)
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                icon={<Calendar className="h-3.5 w-3.5" />}
                                onClick={() => handleCreateStudyFromMessage(m, "plan")}
                              >
                                Tạo Lộ trình học tập (Plan)
                              </DropdownMenuItem>
                            </DropdownMenu>
                          </div>
                        </div>
                      ) : null}
                    </article>
                  )
                })}
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        </div>

        {/* Khung Composer cố định ở cuối */}
        <div className="shrink-0">
          <ChatComposer
            value={input}
            onChange={setInput}
            onSend={() => void sendQuery(input)}
            onCancel={handleCancelRequest}
            busy={busy}
            aiMode={aiMode}
            onModeChange={handleModeChange}
            reasoningMode={reasoningMode}
            onReasoningModeChange={setReasoningMode}
            modelId={localLlmModel}
            onModelChange={handleModelChange}
            currentWorkspace={currentWorkspace}
            notebooks={workspaceNotebooks}
            selectedNotebookId={selectedNotebookId}
            onSelectNotebook={setSelectedNotebookId}
            workspaceDocuments={workspaceDocuments}
            attachedDocIds={scopedAttachedDocIds}
            onToggleAttachDoc={toggleAttachDoc}
            onClearAttachedDocs={() => setAttachedDocIds([])}
            attachedImage={attachedImage}
            onAttachImage={setAttachedImage}
            visionAvailable={status.visionAvailable}
            backendOnline={status.backendOnline}
          />
        </div>
      </div>

      {/* =====================================================================
          PANE PHẢI: TRÍCH DẪN ĐẦY ĐỦ & GHI CHÚ STUDIO (NOTEBOOKLM)
      ===================================================================== */}
      {citationOpen ? (
        <>
          <div className="hidden h-full w-[30%] min-w-[290px] max-w-[400px] shrink-0 xl:flex">
            <CitationPanel
              citations={lastAssistant?.citations ?? []}
              workspaceDocuments={workspaceDocuments}
              attachedDocIds={scopedAttachedDocIds}
              onToggleAttachDoc={toggleAttachDoc}
              notes={workspaceNotes}
              activeTab={rightTab}
              onTabChange={setRightTab}
              onDeleteNote={deleteNote}
              onClose={() => setCitationOpen(false)}
            />
          </div>

          <div className="fixed inset-0 z-40 flex justify-end xl:hidden">
            <button
              type="button"
              aria-label="Đóng bảng ngữ cảnh"
              className="fixed inset-0 bg-[#172B29]/30"
              onClick={() => setCitationOpen(false)}
            />
            <div className="relative z-10 h-full w-96 max-w-[90vw] bg-[#F7FAF9]">
              <CitationPanel
                citations={lastAssistant?.citations ?? []}
                workspaceDocuments={workspaceDocuments}
                attachedDocIds={scopedAttachedDocIds}
                onToggleAttachDoc={toggleAttachDoc}
                notes={workspaceNotes}
                activeTab={rightTab}
                onTabChange={setRightTab}
                onDeleteNote={deleteNote}
                onClose={() => setCitationOpen(false)}
              />
            </div>
          </div>
        </>
      ) : (
        <aside className="hidden h-full w-9 shrink-0 flex-col items-center border-l border-[#DCE7E4] bg-[#F1F6F5] py-2.5 xl:flex">
          <Tooltip content="Mở bảng Ngữ cảnh" side="left">
            <button
              type="button"
              onClick={() => setCitationOpen(true)}
              className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#DCE7E4] bg-white text-[#172B29] transition-colors hover:border-[#087F73] hover:text-[#087F73]"
              aria-label="Mở rộng Context Panel"
            >
              <PanelRightOpen className="h-3.5 w-3.5" />
            </button>
          </Tooltip>
        </aside>
      )}

      <NameDialog
        open={Boolean(renameTarget)}
        title="Đổi tên cuộc trò chuyện"
        initialName={renameTarget?.title ?? ""}
        onClose={() => setRenameTarget(null)}
        onSubmit={(name) => {
          if (renameTarget) {
            void handleRenameConversation(renameTarget.id, name)
            toast({ title: "Đã đổi tên hội thoại", description: name, tone: "success" })
            setRenameTarget(null)
          }
        }}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Xóa cuộc trò chuyện?"
        description={
          deleteTarget
            ? `Bạn có chắc muốn xóa cuộc trò chuyện "${deleteTarget.title}"?`
            : undefined
        }
        onClose={() => setDeleteTarget(null)}
        onConfirm={handleConfirmDeleteConversation}
      />
    </div>
  )
}
