import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { useNavigate, useParams, useSearchParams } from "react-router-dom"
import {
  createConversationApi,
  deleteConversationApi,
  fetchConversationMessagesPage,
  fetchSystemStatus,
  renameConversationApi,
  updateHardwareProfileApi,
} from "@/services/api"
import { Button } from "@/components/ui"
import { getAuthToken } from "@/services/auth-service"
import { getModeDescriptor } from "@/services/chat-service"
import { useAppStore } from "@/store/app-store"
import { nowIso, uid } from "@/utils/format"
import type {
  AIMode,
  ChatImageAttachment,
  ChatMessage,
  Conversation,
  HardwareProfileMode,
  ReasoningMode,
} from "@/types"
import { ChatComposer } from "./ChatComposer"
import { ChatHeaderBar } from "./ChatHeaderBar"
import { ChatEmptyState } from "./ChatEmptyState"
import { ChatMessageItem } from "./ChatMessageItem"
import {
  ChatCitationSidePane,
  ChatConversationDialogs,
  ChatSourcesSidePane,
} from "./ChatSidePanes"
import {
  buildSuggestionCards,
  findPrecedingUserPrompt,
  parseMessageSuggestions,
} from "./chat-utils"
import { useChatStudyActions } from "./useChatStudyActions"
import { useChatSendQuery } from "./useChatSendQuery"

const MESSAGES_PAGE_SIZE = 30

export function ChatPage() {
  const { conversationId } = useParams()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const consumedHeroQueryRef = useRef(false)

  const conversations = useAppStore((s) => s.conversations)
  const workspaces = useAppStore((s) => s.workspaces)
  const notebooks = useAppStore((s) => s.notebooks)
  const documents = useAppStore((s) => s.documents)
  const currentWs = useAppStore((s) => s.currentWorkspaceId)
  const createConversation = useAppStore((s) => s.createConversation)
  const renameConversation = useAppStore((s) => s.renameConversation)
  const deleteConversation = useAppStore((s) => s.deleteConversation)
  const setConversationMessages = useAppStore((s) => s.setConversationMessages)
  const prependConversationMessages = useAppStore((s) => s.prependConversationMessages)
  const messagePagination = useAppStore((s) => s.conversationMessagePagination)
  const setConversationMessagePagination = useAppStore((s) => s.setConversationMessagePagination)

  const saveNote = useAppStore((s) => s.saveNote)
  const notes = useAppStore((s) => s.notes)
  const deleteNote = useAppStore((s) => s.deleteNote)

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
  const [loadingConvId, setLoadingConvId] = useState<string | null>(null)
  const [loadingOlderMessages, setLoadingOlderMessages] = useState(false)
  const loadedConvIdsRef = useRef<Set<string>>(new Set())
  const bottomRef = useRef<HTMLDivElement>(null)

  const currentWorkspace = workspaces.find((w) => w.id === currentWs) ?? workspaces[0]
  const currentWsId = currentWorkspace?.id ?? "ws_default"

  // Reset trạng thái tài liệu / notebook đính kèm khi người dùng chuyển Workspace
  const [prevWsId, setPrevWsId] = useState(currentWsId)
  if (prevWsId !== currentWsId) {
    setPrevWsId(currentWsId)
    setAttachedDocIds([])
    setSelectedNotebookId(null)
    setAttachedImage(null)
  }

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

  const activeMsgPagination = conversation?.id ? messagePagination[conversation.id] : undefined

  useEffect(() => {
    const convId = conversation?.id
    if (!convId || !getAuthToken()) return
    const hasPaginationMeta = Boolean(messagePagination[convId])
    if (loadedConvIdsRef.current.has(convId) && hasPaginationMeta) return
    if (conversation.messages.length > 0 && hasPaginationMeta) {
      loadedConvIdsRef.current.add(convId)
      return
    }

    let active = true
    const controller = new AbortController()
    const alreadyHasMessages = conversation.messages.length > 0
    if (!alreadyHasMessages) {
      Promise.resolve().then(() => {
        if (active) setLoadingConvId(convId)
      })
    }
    fetchConversationMessagesPage(convId, {
      limit: MESSAGES_PAGE_SIZE,
      offset: 0,
      order: "desc",
      signal: controller.signal,
    })
      .then((page) => {
        if (active && !controller.signal.aborted) {
          loadedConvIdsRef.current.add(convId)
          if (!alreadyHasMessages) {
            setConversationMessages(convId, page.items)
          }
          const loadedCount = alreadyHasMessages
            ? Math.max(conversation.messages.length, page.items.length)
            : page.items.length
          setConversationMessagePagination(convId, {
            total: page.total,
            hasMore: loadedCount < page.total,
            offset: loadedCount,
          })
          setLoadingConvId((cur) => (cur === convId ? null : cur))
        }
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return
        console.error("Failed to load conversation messages:", err)
        if (active) setLoadingConvId((cur) => (cur === convId ? null : cur))
      })

    return () => {
      active = false
      controller.abort()
      setLoadingConvId((cur) => (cur === convId ? null : cur))
    }
  }, [
    conversation?.id,
    conversation?.messages.length,
    messagePagination,
    setConversationMessages,
    setConversationMessagePagination,
  ])

  const handleLoadOlderMessages = async () => {
    const convId = conversation?.id
    if (!convId || !activeMsgPagination?.hasMore || loadingOlderMessages) return
    const nextOffset = Math.max(activeMsgPagination.offset, conversation.messages.length)
    setLoadingOlderMessages(true)
    try {
      const page = await fetchConversationMessagesPage(convId, {
        limit: MESSAGES_PAGE_SIZE,
        offset: nextOffset,
        order: "desc",
      })
      prependConversationMessages(convId, page.items)
      const nextLoaded = nextOffset + page.items.length
      setConversationMessagePagination(convId, {
        total: page.total,
        hasMore: page.hasMore && nextLoaded < page.total,
        offset: nextLoaded,
      })
    } catch {
      toast({ title: "Không thể tải thêm tin nhắn cũ hơn lúc này", tone: "error" })
    } finally {
      setLoadingOlderMessages(false)
    }
  }

  const loadingMessages = Boolean(conversation?.id && loadingConvId === conversation.id)

  useEffect(() => {
    const onStudioTab = (ev: Event) => {
      const detail = (ev as CustomEvent<string>).detail
      if (detail === "citations" || detail === "notes") {
        setRightTab(detail)
        setCitationOpen(true)
      }
    }
    window.addEventListener("studio-context-tab", onStudioTab)
    return () => {
      window.removeEventListener("studio-context-tab", onStudioTab)
    }
  }, [setCitationOpen])

  useEffect(() => {
    if (conversationId) {
      const targetConv = conversations.find((c) => c.id === conversationId)
      if (targetConv && targetConv.workspaceId !== currentWsId) {
        navigate(wsConversations[0] ? `/chat/${wsConversations[0].id}` : "/chat", {
          replace: true,
        })
      }
    } else if (wsConversations[0]) {
      navigate(`/chat/${wsConversations[0].id}`, { replace: true })
    }
  }, [conversationId, currentWsId, conversations, wsConversations, navigate])

  const scopedAttachedDocIds = useMemo(
    () => attachedDocIds.filter((id) => workspaceDocuments.some((d) => d.id === id)),
    [attachedDocIds, workspaceDocuments],
  )
  const scopedNotebookId = useMemo(
    () =>
      selectedNotebookId && workspaceNotebooks.some((n) => n.id === selectedNotebookId)
        ? selectedNotebookId
        : null,
    [selectedNotebookId, workspaceNotebooks],
  )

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

  const { busy, sendQuery, handleCancelRequest } = useChatSendQuery({
    currentWsId,
    conversation,
    workspaceDocuments,
    selectedNotebookId: scopedNotebookId,
    scopedAttachedDocIds,
    attachedImage,
    reasoningMode,
    aiMode,
    localLlmModel,
    backendOnline: status.backendOnline,
    webSearchEnabled,
    confirmBeforeExternal,
    onClearComposer: () => {
      setInput("")
      setAttachedImage(null)
    },
    onRenameConversation: handleRenameConversation,
  })

  useEffect(() => {
    if (consumedHeroQueryRef.current) return
    const q = searchParams.get("q")?.trim()
    if (!q) return
    consumedHeroQueryRef.current = true
    const next = new URLSearchParams(searchParams)
    next.delete("q")
    setSearchParams(next, { replace: true })
    void sendQuery(q)
  }, [searchParams, sendQuery, setSearchParams])

  const lastMessageId =
    conversation && conversation.messages.length > 0
      ? conversation.messages[conversation.messages.length - 1].id
      : null

  useEffect(() => {
    if (!lastMessageId && !busy) return
    bottomRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [lastMessageId, busy])

  const lastAssistant = useMemo(
    () => [...(conversation?.messages ?? [])].reverse().find((m) => m.role === "assistant"),
    [conversation?.messages],
  )
  const readyDocs = useMemo(
    () => workspaceDocuments.filter((d) => d.status === "ready"),
    [workspaceDocuments],
  )
  const suggestionCards = useMemo(
    () => buildSuggestionCards(readyDocs, workspaceDocuments),
    [readyDocs, workspaceDocuments],
  )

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
    toast({ title: "Đã đổi mô hình trả lời", tone: "info" })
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
      navigate(remaining[0] ? `/chat/${remaining[0].id}` : "/chat")
    }
  }

  const getPrecedingUserPrompt = (assistantMsgId: string) =>
    findPrecedingUserPrompt(conversation?.messages, assistantMsgId)

  const handleCopyMessage = useCallback(
    async (msg: ChatMessage) => {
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
    },
    [toast],
  )

  const handleFeedback = useCallback(
    (msgId: string, vote: "up" | "down") => {
      setFeedbackMap((prev) => ({ ...prev, [msgId]: vote }))
      toast({
        title: vote === "up" ? "Cảm ơn phản hồi của bạn" : "Đã ghi nhận phản hồi",
        tone: "info",
      })
    },
    [toast],
  )

  const { handleCreateStudyFromMessage, handlePinAnswerToNote } = useChatStudyActions({
    currentWsId,
    conversation,
    workspaceNotebooks,
    workspaceDocuments,
    selectedNotebookId: scopedNotebookId,
    scopedAttachedDocIds,
    backendOnline: status.backendOnline,
    findPrecedingUserPrompt: getPrecedingUserPrompt,
    onPinnedMessage: (msgId) => {
      setPinnedMsgIds((prev) => ({ ...prev, [msgId]: true }))
      setRightTab("notes")
      setCitationOpen(true)
    },
  })

  // Giữ tham chiếu ổn định cho toàn bộ callbacks truyền vào React.memo(ChatMessageItem)
  // để các tin nhắn lịch sử có 0 lượt re-render trong suốt quá trình tin nhắn mới đang stream SSE.
  const stableHandlersRef = useRef({
    sendQuery,
    getPrecedingUserPrompt,
    handlePinAnswerToNote,
    handleCreateStudyFromMessage,
    saveNote,
    toast,
    currentWsId,
    scopedNotebookId,
    scopedAttachedDocIds,
  })
  useEffect(() => {
    stableHandlersRef.current = {
      sendQuery,
      getPrecedingUserPrompt,
      handlePinAnswerToNote,
      handleCreateStudyFromMessage,
      saveNote,
      toast,
      currentWsId,
      scopedNotebookId,
      scopedAttachedDocIds,
    }
  })

  const handleRetryMessage = useCallback((msgId: string) => {
    const prompt = stableHandlersRef.current.getPrecedingUserPrompt(msgId)
    if (prompt) void stableHandlersRef.current.sendQuery(prompt, msgId)
  }, [])

  const handleAskSuggestion = useCallback((sug: string) => {
    void stableHandlersRef.current.sendQuery(sug)
  }, [])

  const handlePinMessageToNote = useCallback((msg: ChatMessage) => {
    void stableHandlersRef.current.handlePinAnswerToNote(msg)
  }, [])

  const handleCopyMessageStable = useCallback(
    (msg: ChatMessage) => {
      void handleCopyMessage(msg)
    },
    [handleCopyMessage],
  )

  const handleCreateStudyStable = useCallback(
    (msg: ChatMessage, kind: Parameters<typeof handleCreateStudyFromMessage>[1]) => {
      void stableHandlersRef.current.handleCreateStudyFromMessage(msg, kind)
    },
    [],
  )

  const handleOpenStudyTab = useCallback(
    (tab: string) => {
      navigate(`/study?tab=${tab}`)
    },
    [navigate],
  )

  const handleSaveComposedNote = useCallback((title: string, content: string) => {
    const cur = stableHandlersRef.current
    cur.saveNote({
      id: uid("note"),
      workspaceId: cur.currentWsId,
      notebookId: cur.scopedNotebookId,
      documentId: cur.scopedAttachedDocIds[0] ?? null,
      title,
      content,
      updatedAt: nowIso(),
    })
    cur.toast({ title: "Đã lưu văn bản vào Ghi chú Học liệu", tone: "success" })
  }, [])

  const toggleAttachDoc = (docId: string) => {
    setAttachedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId],
    )
  }

  const handleSwitchHardwareProfile = async (mode: HardwareProfileMode) => {
    if (switchingProfile) return
    setSwitchingProfile(true)
    try {
      const res = await updateHardwareProfileApi(mode)
      const fresh = await fetchSystemStatus().catch(() => null)
      if (fresh) setStatus(fresh)
      else if (res.hardwareProfile) setStatus({ ...status, hardwareProfile: res.hardwareProfile })
      toast({
        title: `Đã chuyển cấu hình: ${res.hardwareProfile?.activeLabel || mode}`,
        description: res.message,
        tone: "success",
      })
    } catch {
      toast({ title: "Không thể đổi cấu hình hiệu năng lúc này", tone: "error" })
    } finally {
      setSwitchingProfile(false)
    }
  }

  const citationCount = lastAssistant?.citations.length ?? 0

  return (
    <div className="relative flex h-full w-full min-w-0 overflow-hidden bg-white">
      <ChatSourcesSidePane
        open={sourcesOpen}
        workspaceId={currentWsId}
        notebookId={scopedNotebookId}
        documents={workspaceDocuments}
        attachedDocIds={scopedAttachedDocIds}
        busy={busy}
        onToggleDoc={toggleAttachDoc}
        onSelectAllDocs={() => setAttachedDocIds(workspaceDocuments.map((d) => d.id))}
        onClearDocs={() => setAttachedDocIds([])}
        onAskQuestion={(q) => void sendQuery(q)}
        onOpen={() => setSourcesOpen(true)}
        onClose={() => setSourcesOpen(false)}
      />

      <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden bg-white">
        <ChatHeaderBar
          sourcesOpen={sourcesOpen}
          onOpenSources={() => setSourcesOpen(true)}
          documentsCount={workspaceDocuments.length}
          conversation={conversation}
          onRenameInline={(convId, next) => {
            void handleRenameConversation(convId, next)
            toast({ title: "Đã đổi tên hội thoại", tone: "success" })
          }}
          status={status}
          switchingProfile={switchingProfile}
          onSwitchHardwareProfile={(mode) => void handleSwitchHardwareProfile(mode)}
          aiMode={aiMode}
          onModeChange={handleModeChange}
          citationOpen={citationOpen}
          onToggleCitationOpen={() => setCitationOpen(!citationOpen)}
          citationCount={citationCount}
          notesCount={workspaceNotes.length}
          onCreateConversation={() => void handleCreateConversation()}
          onOpenRenameDialog={setRenameTarget}
          onOpenDeleteDialog={setDeleteTarget}
        />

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
              <ChatEmptyState
                suggestionCards={suggestionCards}
                onSelectPrompt={(prompt) => void sendQuery(prompt)}
              />
            ) : (
              <div className="space-y-6 pb-4">
                {activeMsgPagination?.hasMore ? (
                  <div className="flex justify-center pt-1">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={loadingOlderMessages}
                      onClick={() => void handleLoadOlderMessages()}
                    >
                      {loadingOlderMessages
                        ? "Đang tải thêm tin nhắn..."
                        : `Tải thêm tin nhắn cũ hơn (còn ${Math.max(0, activeMsgPagination.total - conversation.messages.length)})`}
                    </Button>
                  </div>
                ) : null}
                {conversation.messages.map((m) => (
                  <ChatMessageItem
                    key={m.id}
                    message={m}
                    documents={documents}
                    notebooks={notebooks}
                    busy={busy}
                    isCopied={copiedMsgId === m.id}
                    isPinned={Boolean(pinnedMsgIds[m.id])}
                    vote={feedbackMap[m.id]}
                    onSelectCitation={setActiveCitation}
                    onRetry={handleRetryMessage}
                    onAskSuggestion={handleAskSuggestion}
                    onPinToNote={handlePinMessageToNote}
                    onCopy={handleCopyMessageStable}
                    onFeedback={handleFeedback}
                    onCreateStudy={handleCreateStudyStable}
                    onOpenStudyTab={handleOpenStudyTab}
                    onSaveComposedNote={handleSaveComposedNote}
                  />
                ))}
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        </div>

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
            selectedNotebookId={scopedNotebookId}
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

      <ChatCitationSidePane
        open={citationOpen}
        citations={lastAssistant?.citations ?? []}
        workspaceDocuments={workspaceDocuments}
        attachedDocIds={scopedAttachedDocIds}
        notes={workspaceNotes}
        activeTab={rightTab}
        onToggleAttachDoc={toggleAttachDoc}
        onTabChange={setRightTab}
        onDeleteNote={deleteNote}
        onOpen={() => setCitationOpen(true)}
        onClose={() => setCitationOpen(false)}
      />

      <ChatConversationDialogs
        renameTarget={renameTarget}
        deleteTarget={deleteTarget}
        onCloseRename={() => setRenameTarget(null)}
        onSubmitRename={(name) => {
          if (renameTarget) {
            void handleRenameConversation(renameTarget.id, name)
            toast({ title: "Đã đổi tên hội thoại", description: name, tone: "success" })
            setRenameTarget(null)
          }
        }}
        onCloseDelete={() => setDeleteTarget(null)}
        onConfirmDelete={handleConfirmDeleteConversation}
      />
    </div>
  )
}
