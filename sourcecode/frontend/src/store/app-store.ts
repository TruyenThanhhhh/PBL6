import { create } from "zustand"
import { persist } from "zustand/middleware"
import type {
  AIMode,
  Activity,
  ChatMessage,
  Citation,
  Conversation,
  Flashcard,
  FlashcardDeck,
  KnowledgeDocument,
  Note,
  Notebook,
  Quiz,
  ResearchProject,
  SavedSummary,
  StudyTask,
  SystemStatus,
  Toast,
  Workspace,
} from "@/types"
import {
  seedActivities,
  seedConversations,
  seedDocuments,
  seedFlashcards,
  seedNotebooks,
  seedNotes,
  seedQuizzes,
  seedResearch,
  seedWorkspaces,
} from "@/services/mock-data"
import { fileKindFromName, nowIso, uid } from "@/utils/format"
import { registerSessionClearHandler, STORE_STORAGE_KEY } from "@/services/auth-service"

const seedStudyTasks: StudyTask[] = [
  {
    id: "st_1",
    workspaceId: "ws_research",
    documentId: "doc_hybrid_rag",
    title: "Đọc tóm tắt cơ chế kết hợp Dense Retrieval và BM25",
    dueDate: "2026-10-30",
    completed: true,
    isMock: true,
  },
  {
    id: "st_2",
    workspaceId: "ws_research",
    documentId: "doc_hybrid_rag",
    title: "Hoàn thành bài Quiz kiểm tra công thức RRF & Reranker",
    dueDate: "2026-11-02",
    completed: false,
    isMock: true,
  },
  {
    id: "st_3",
    workspaceId: "ws_research",
    documentId: "doc_citation",
    title: "Ôn lại các thẻ Flashcard ở trạng thái Cần ôn tập",
    dueDate: "2026-11-05",
    completed: false,
    isMock: true,
  },
]

interface AppState {
  theme: "light" | "dark"
  language: "vi" | "en"
  sidebarCollapsed: boolean
  mobileNavOpen: boolean
  citationOpen: boolean
  citationPanelWidth: number
  activeCitation: number | null
  currentWorkspaceId: string
  aiMode: AIMode
  defaultAiMode: AIMode
  webSearchEnabled: boolean
  confirmBeforeExternal: boolean
  localLlmModel: string
  embeddingModel: string
  vectorDb: string
  storagePath: string
  status: SystemStatus
  workspaces: Workspace[]
  notebooks: Notebook[]
  documents: KnowledgeDocument[]
  notes: Note[]
  savedSummaries: SavedSummary[]
  conversations: Conversation[]
  conversationMessagePagination: Record<
    string,
    { total: number; hasMore: boolean; offset: number }
  >
  researchProjects: ResearchProject[]
  quizzes: Quiz[]
  flashcards: Flashcard[]
  flashcardDecks: FlashcardDeck[]
  studyTasks: StudyTask[]
  activities: Activity[]
  toasts: Toast[]
  seedVersion: number

  setTheme: (theme: "light" | "dark") => void
  setLanguage: (language: "vi" | "en") => void
  toggleSidebar: () => void
  setMobileNavOpen: (open: boolean) => void
  setCitationOpen: (open: boolean) => void
  setCitationPanelWidth: (width: number) => void
  setActiveCitation: (ref: number | null) => void
  setCurrentWorkspace: (id: string) => void
  setAiMode: (mode: AIMode) => void
  updateSettings: (
    patch: Partial<
      Pick<
        AppState,
        | "defaultAiMode"
        | "webSearchEnabled"
        | "confirmBeforeExternal"
        | "localLlmModel"
        | "embeddingModel"
        | "vectorDb"
        | "storagePath"
        | "language"
      >
    >,
  ) => void
  setStatus: (status: SystemStatus) => void
  toast: (toast: Omit<Toast, "id">) => void
  dismissToast: (id: string) => void
  log: (text: string, kind: Activity["kind"]) => void

  createWorkspace: (
    name: string,
    description: string,
    category?: string,
    icon?: string,
  ) => Workspace
  renameWorkspace: (id: string, name: string) => void
  updateWorkspace: (id: string, patch: Partial<Workspace>) => void
  deleteWorkspace: (id: string) => void
  createNotebook: (workspaceId: string, name: string) => Notebook
  renameNotebook: (id: string, name: string) => void
  deleteNotebook: (id: string) => void
  moveNotebook: (id: string, workspaceId: string) => void

  addDocument: (doc: KnowledgeDocument) => void
  updateDocument: (id: string, patch: Partial<KnowledgeDocument>) => void
  deleteDocument: (id: string) => void
  replaceDocumentsFromBackend: (docs: KnowledgeDocument[], workspaceId?: string) => void
  mergeWorkspaceDocumentsFromBackend: (
    workspaceId: string,
    docs: KnowledgeDocument[],
    replace?: boolean,
  ) => void
  mergeWorkspacesFromBackend: (rows: Workspace[]) => void
  replaceWorkspacesFromBackend: (rows: Workspace[]) => void

  saveNote: (note: Note) => void
  deleteNote: (id: string) => void

  saveSavedSummary: (summary: SavedSummary) => void
  deleteSavedSummary: (id: string) => void

  createConversation: (workspaceId: string, title?: string) => Conversation
  renameConversation: (id: string, title: string) => void
  deleteConversation: (id: string) => void
  replaceConversationsFromBackend: (convs: Conversation[], workspaceId?: string) => void
  setConversationMessages: (convId: string, messages: ChatMessage[]) => void
  prependConversationMessages: (convId: string, olderMessages: ChatMessage[]) => void
  setConversationMessagePagination: (
    convId: string,
    meta: { total: number; hasMore: boolean; offset: number },
  ) => void
  appendMessage: (conversationId: string, message: ChatMessage) => void
  updateMessage: (conversationId: string, messageId: string, patch: Partial<ChatMessage>) => void

  upsertResearch: (project: ResearchProject) => void
  renameResearch: (id: string, title: string) => void
  deleteResearch: (id: string) => void
  replaceResearchFromBackend: (workspaceId: string, rows: ResearchProject[]) => void

  upsertQuiz: (quiz: Quiz) => void
  deleteQuiz: (id: string) => void
  replaceWorkspaceQuizzes: (workspaceId: string, rows: Quiz[]) => void
  upsertFlashcardDeck: (deck: FlashcardDeck) => void
  deleteFlashcardDeck: (id: string) => void
  replaceWorkspaceFlashcardDecks: (workspaceId: string, rows: FlashcardDeck[]) => void
  setFlashStatus: (id: string, status: Flashcard["status"]) => void
  addFlashcards: (cards: Flashcard[]) => void
  deleteFlashcard: (id: string) => void

  addStudyTask: (task: StudyTask) => void
  updateStudyTask: (id: string, patch: Partial<StudyTask>) => void
  toggleStudyTask: (id: string) => void
  deleteStudyTask: (id: string) => void

  clearLocalData: () => void
  resetSessionData: () => void
}

const SEED_VERSION = 5

const emptyStatus: SystemStatus = {
  backendOnline: false,
  ollamaRunning: false,
  ollamaModels: [],
  internetOnline: typeof navigator !== "undefined" ? navigator.onLine : true,
  usingMock: true,
  message: "Đang dùng dữ liệu mô phỏng cho đến khi backend phản hồi.",
}

export const useAppStore = create<AppState>()(
  persist(
    (set, get) => ({
      theme: "light",
      language: "vi",
      sidebarCollapsed: false,
      mobileNavOpen: false,
      citationOpen: false,
      citationPanelWidth: 320,
      activeCitation: null,
      currentWorkspaceId: "ws_default",
      aiMode: "auto",
      defaultAiMode: "auto",
      webSearchEnabled: false,
      confirmBeforeExternal: true,
      localLlmModel: "auto",
      embeddingModel: "BGE-M3 (dự kiến)",
      vectorDb: "SQLite FTS5 + Vector (dự kiến)",
      storagePath: "./sourcecode/backend/data",
      status: emptyStatus,
      workspaces: seedWorkspaces,
      notebooks: seedNotebooks,
      documents: seedDocuments,
      notes: seedNotes,
      savedSummaries: [],
      conversations: seedConversations,
      conversationMessagePagination: {},
      researchProjects: seedResearch,
      quizzes: seedQuizzes,
      flashcards: seedFlashcards,
      flashcardDecks: [],
      studyTasks: seedStudyTasks,
      activities: seedActivities,
      toasts: [],
      seedVersion: SEED_VERSION,

      setTheme: (theme) => {
        set({ theme })
        document.documentElement.classList.toggle("dark", theme === "dark")
      },
      setLanguage: (language) => set({ language }),
      toggleSidebar: () => set({ sidebarCollapsed: !get().sidebarCollapsed }),
      setMobileNavOpen: (mobileNavOpen) => set({ mobileNavOpen }),
      setCitationOpen: (citationOpen) => set({ citationOpen }),
      setCitationPanelWidth: (citationPanelWidth) =>
        set({ citationPanelWidth: Math.min(460, Math.max(280, citationPanelWidth)) }),
      setActiveCitation: (activeCitation) => set({ activeCitation, citationOpen: true }),
      setCurrentWorkspace: (currentWorkspaceId) => set({ currentWorkspaceId }),
      setAiMode: (aiMode) => set({ aiMode }),
      updateSettings: (patch) => set(patch),
      setStatus: (status) => set({ status }),
      toast: (toast) => {
        const id = uid("toast")
        set({ toasts: [...get().toasts, { ...toast, id }] })
        window.setTimeout(() => get().dismissToast(id), 4000)
      },
      dismissToast: (id) => set({ toasts: get().toasts.filter((t) => t.id !== id) }),
      log: (text, kind) =>
        set({
          activities: [{ id: uid("act"), text, at: nowIso(), kind }, ...get().activities].slice(
            0,
            40,
          ),
        }),

      createWorkspace: (name, description, category, icon) => {
        const ws: Workspace = {
          id: uid("ws"),
          name,
          description,
          category: category || "Dự án",
          icon: icon || "folders",
          createdAt: nowIso(),
          updatedAt: nowIso(),
        }
        set({ workspaces: [ws, ...get().workspaces], currentWorkspaceId: ws.id })
        get().log(`Tạo workspace ${name}`, "workspace")
        return ws
      },
      updateWorkspace: (id, patch) =>
        set({
          workspaces: get().workspaces.map((w) =>
            w.id === id ? { ...w, ...patch, updatedAt: nowIso() } : w,
          ),
        }),
      renameWorkspace: (id, name) =>
        set({
          workspaces: get().workspaces.map((w) =>
            w.id === id ? { ...w, name, updatedAt: nowIso() } : w,
          ),
        }),
      deleteWorkspace: (id) => {
        const next = get().workspaces.filter((w) => w.id !== id)
        set({
          workspaces: next,
          notebooks: get().notebooks.filter((n) => n.workspaceId !== id),
          documents: get().documents.filter((d) => d.workspaceId !== id),
          notes: get().notes.filter((n) => n.workspaceId !== id),
          conversations: get().conversations.filter((c) => c.workspaceId !== id),
          researchProjects: get().researchProjects.filter((p) => p.workspaceId !== id),
          quizzes: get().quizzes.filter((q) => q.workspaceId !== id),
          flashcards: get().flashcards.filter((f) => f.workspaceId !== id),
          flashcardDecks: (get().flashcardDecks ?? []).filter((d) => d.workspaceId !== id),
          studyTasks: get().studyTasks.filter((t) => t.workspaceId !== id),
          currentWorkspaceId:
            get().currentWorkspaceId === id ? next[0]?.id ?? "" : get().currentWorkspaceId,
        })
        get().log("Đã xóa một workspace", "workspace")
      },
      createNotebook: (workspaceId, name) => {
        const nb: Notebook = { id: uid("nb"), workspaceId, name, createdAt: nowIso() }
        set({
          notebooks: [...get().notebooks, nb],
          workspaces: get().workspaces.map((w) =>
            w.id === workspaceId ? { ...w, updatedAt: nowIso() } : w,
          ),
        })
        return nb
      },
      renameNotebook: (id, name) =>
        set({
          notebooks: get().notebooks.map((n) => (n.id === id ? { ...n, name } : n)),
        }),
      deleteNotebook: (id) =>
        set({
          notebooks: get().notebooks.filter((n) => n.id !== id),
          documents: get().documents.map((d) =>
            d.notebookId === id ? { ...d, notebookId: null } : d,
          ),
          notes: get().notes.map((n) => (n.notebookId === id ? { ...n, notebookId: null } : n)),
        }),
      moveNotebook: (id, workspaceId) =>
        set({
          notebooks: get().notebooks.map((n) => (n.id === id ? { ...n, workspaceId } : n)),
          documents: get().documents.map((d) =>
            d.notebookId === id ? { ...d, workspaceId } : d,
          ),
          notes: get().notes.map((n) => (n.notebookId === id ? { ...n, workspaceId } : n)),
        }),

      addDocument: (doc) => {
        set({ documents: [doc, ...get().documents] })
        get().log(`Tải lên ${doc.fileName}`, "document")
      },
      updateDocument: (id, patch) =>
        set({
          documents: get().documents.map((d) => (d.id === id ? { ...d, ...patch } : d)),
        }),
      deleteDocument: (id) => {
        const target = get().documents.find((d) => d.id === id)
        set({
          documents: get().documents.filter((d) => d.id !== id),
          workspaces: target
            ? get().workspaces.map((w) =>
                w.id === target.workspaceId && w.docCount != null
                  ? { ...w, docCount: Math.max(0, w.docCount - 1) }
                  : w,
              )
            : get().workspaces,
        })
        get().log("Đã xóa một tài liệu", "document")
      },
      replaceDocumentsFromBackend: (docs, workspaceId) =>
        set({
          documents: workspaceId
            ? [
                ...docs,
                ...get().documents.filter((d) => d.workspaceId !== workspaceId && !d.mock),
              ]
            : docs,
        }),
      mergeWorkspaceDocumentsFromBackend: (workspaceId, docs, replace = false) => {
        const current = get().documents
        const otherWsDocs = current.filter((d) => d.workspaceId !== workspaceId)
        if (replace) {
          set({ documents: [...docs, ...otherWsDocs] })
          return
        }
        const existingWsDocs = current.filter((d) => d.workspaceId === workspaceId)
        const seen = new Set(existingWsDocs.map((d) => d.id))
        const appended = docs.filter((d) => !seen.has(d.id))
        set({ documents: [...existingWsDocs, ...appended, ...otherWsDocs] })
      },
      mergeWorkspacesFromBackend: (rows) => {
        const local = get().workspaces
        const incomingById = new Map(rows.map((r) => [r.id, r]))
        const updated = local.map((l) => (incomingById.has(l.id) ? { ...l, ...incomingById.get(l.id)! } : l))
        const existingIds = new Set(local.map((l) => l.id))
        const added = rows.filter((r) => !existingIds.has(r.id))
        set({ workspaces: [...added, ...updated] })
      },
      replaceWorkspacesFromBackend: (rows) => {
        if (!rows.length) return
        const currentId = get().currentWorkspaceId
        set({
          workspaces: rows,
          currentWorkspaceId: rows.some((w) => w.id === currentId) ? currentId : rows[0].id,
        })
      },

      saveNote: (note) => {
        const exists = get().notes.some((n) => n.id === note.id)
        set({
          notes: exists
            ? get().notes.map((n) => (n.id === note.id ? note : n))
            : [note, ...get().notes],
        })
      },
      deleteNote: (id) => set({ notes: get().notes.filter((n) => n.id !== id) }),

      saveSavedSummary: (summary) => {
        const currentList = get().savedSummaries ?? []
        const exists = currentList.some((s) => s.id === summary.id)
        set({
          savedSummaries: exists
            ? currentList.map((s) => (s.id === summary.id ? summary : s))
            : [summary, ...currentList],
        })
      },
      deleteSavedSummary: (id) =>
        set({
          savedSummaries: (get().savedSummaries ?? []).filter((s) => s.id !== id),
        }),

      createConversation: (workspaceId, title = "Cuộc trò chuyện mới") => {
        const conv: Conversation = {
          id: uid("conv"),
          workspaceId,
          title,
          updatedAt: nowIso(),
          messages: [],
        }
        set({ conversations: [conv, ...get().conversations] })
        return conv
      },
      renameConversation: (id, title) =>
        set({
          conversations: get().conversations.map((c) => (c.id === id ? { ...c, title } : c)),
        }),
      deleteConversation: (id) =>
        set((state) => {
          const restPagination = { ...state.conversationMessagePagination }
          delete restPagination[id]
          return {
            conversations: state.conversations.filter((c) => c.id !== id),
            conversationMessagePagination: restPagination,
          }
        }),
      replaceConversationsFromBackend: (rows, workspaceId) => {
        const currentList = get().conversations
        const existingMap = new Map(currentList.map((c) => [c.id, c.messages]))
        const updated = rows.map((r) => ({
          ...r,
          messages: (existingMap.get(r.id)?.length ?? 0) > 0 ? existingMap.get(r.id)! : r.messages,
        }))
        if (!workspaceId) {
          set({ conversations: updated })
          return
        }
        const validWsIds = new Set(get().workspaces.map((w) => w.id))
        const others = currentList.filter(
          (c) =>
            c.workspaceId !== workspaceId &&
            (validWsIds.size === 0 || validWsIds.has(c.workspaceId)),
        )
        set({ conversations: [...updated, ...others] })
      },
      setConversationMessages: (convId, messages) =>
        set({
          conversations: get().conversations.map((c) =>
            c.id === convId ? { ...c, messages } : c,
          ),
        }),
      prependConversationMessages: (convId, olderMessages) =>
        set({
          conversations: get().conversations.map((c) => {
            if (c.id !== convId) return c
            const existingIds = new Set(c.messages.map((m) => m.id))
            const uniqueOlder = olderMessages.filter((m) => !existingIds.has(m.id))
            return { ...c, messages: [...uniqueOlder, ...c.messages] }
          }),
        }),
      setConversationMessagePagination: (convId, meta) =>
        set((state) => ({
          conversationMessagePagination: {
            ...state.conversationMessagePagination,
            [convId]: meta,
          },
        })),
      appendMessage: (conversationId, message) =>
        set((state) => {
          const prevMeta = state.conversationMessagePagination[conversationId]
          return {
            conversations: state.conversations.map((c) =>
              c.id === conversationId
                ? { ...c, updatedAt: nowIso(), messages: [...c.messages, message] }
                : c,
            ),
            conversationMessagePagination: prevMeta
              ? {
                  ...state.conversationMessagePagination,
                  [conversationId]: {
                    ...prevMeta,
                    total: prevMeta.total + 1,
                    offset: prevMeta.offset + 1,
                  },
                }
              : state.conversationMessagePagination,
          }
        }),
      updateMessage: (conversationId, messageId, patch) =>
        set({
          conversations: get().conversations.map((c) =>
            c.id === conversationId
              ? {
                  ...c,
                  messages: c.messages.map((m) => (m.id === messageId ? { ...m, ...patch } : m)),
                }
              : c,
          ),
        }),

      upsertResearch: (project) => {
        const exists = get().researchProjects.some((p) => p.id === project.id)
        set({
          researchProjects: exists
            ? get().researchProjects.map((p) => (p.id === project.id ? project : p))
            : [project, ...get().researchProjects],
        })
      },
      renameResearch: (id, title) =>
        set({
          researchProjects: get().researchProjects.map((p) =>
            p.id === id ? { ...p, title, updatedAt: nowIso() } : p,
          ),
        }),
      deleteResearch: (id) =>
        set({
          researchProjects: get().researchProjects.filter((p) => p.id !== id),
        }),
      replaceResearchFromBackend: (workspaceId, rows) =>
        set({
          researchProjects: [
            ...rows,
            ...get().researchProjects.filter(
              (p) => p.workspaceId !== workspaceId && !p.isMock,
            ),
          ],
        }),

      upsertQuiz: (quiz) =>
        set({
          quizzes: get().quizzes.some((q) => q.id === quiz.id)
            ? get().quizzes.map((q) => (q.id === quiz.id ? quiz : q))
            : [quiz, ...get().quizzes],
        }),
      deleteQuiz: (id) =>
        set({ quizzes: get().quizzes.filter((q) => q.id !== id) }),
      replaceWorkspaceQuizzes: (workspaceId, rows) =>
        set({
          quizzes: [...rows, ...get().quizzes.filter((q) => q.workspaceId !== workspaceId)],
        }),
      upsertFlashcardDeck: (deck) => {
        const list = get().flashcardDecks ?? []
        const exists = list.some((d) => d.id === deck.id)
        set({
          flashcardDecks: exists
            ? list.map((d) => (d.id === deck.id ? deck : d))
            : [deck, ...list],
        })
      },
      deleteFlashcardDeck: (id) =>
        set({
          flashcardDecks: (get().flashcardDecks ?? []).filter((d) => d.id !== id),
        }),
      replaceWorkspaceFlashcardDecks: (workspaceId, rows) =>
        set({
          flashcardDecks: [
            ...rows,
            ...(get().flashcardDecks ?? []).filter((d) => d.workspaceId !== workspaceId),
          ],
        }),
      setFlashStatus: (id, status) =>
        set({
          flashcards: get().flashcards.map((f) => (f.id === id ? { ...f, status } : f)),
        }),
      addFlashcards: (cards) => set({ flashcards: [...cards, ...get().flashcards] }),
      deleteFlashcard: (id) =>
        set({ flashcards: get().flashcards.filter((f) => f.id !== id) }),

      addStudyTask: (task) =>
        set({ studyTasks: [task, ...get().studyTasks] }),
      updateStudyTask: (id, patch) =>
        set({
          studyTasks: get().studyTasks.map((t) => (t.id === id ? { ...t, ...patch } : t)),
        }),
      toggleStudyTask: (id) =>
        set({
          studyTasks: get().studyTasks.map((t) =>
            t.id === id ? { ...t, completed: !t.completed } : t,
          ),
        }),
      deleteStudyTask: (id) =>
        set({ studyTasks: get().studyTasks.filter((t) => t.id !== id) }),

      clearLocalData: () => {
        set({
          workspaces: seedWorkspaces,
          notebooks: seedNotebooks,
          documents: seedDocuments,
          notes: seedNotes,
          savedSummaries: [],
          conversations: seedConversations,
          researchProjects: seedResearch,
          quizzes: seedQuizzes,
          flashcards: seedFlashcards,
          flashcardDecks: [],
          studyTasks: seedStudyTasks,
          activities: seedActivities,
          seedVersion: SEED_VERSION,
        })
        get().toast({ title: "Đã khôi phục dữ liệu mẫu", tone: "warning" })
      },

      resetSessionData: () => {
        set({
          citationOpen: false,
          activeCitation: null,
          currentWorkspaceId: "",
          workspaces: [],
          notebooks: [],
          documents: [],
          notes: [],
          savedSummaries: [],
          conversations: [],
          researchProjects: [],
          quizzes: [],
          flashcards: [],
          flashcardDecks: [],
          studyTasks: [],
          activities: [],
          toasts: [],
        })
      },
    }),
    {
      name: STORE_STORAGE_KEY,
      version: 5,
      migrate: (persistedState: unknown, version: number) => {
        const state = (persistedState ?? {}) as Record<string, unknown>
        if (version < 4) {
          return {
            ...state,
            workspaces: seedWorkspaces,
            documents: seedDocuments,
            currentWorkspaceId: (state.currentWorkspaceId as string) || "ws_default",
            localLlmModel: "auto",
            seedVersion: 5,
          }
        }
        if (version < 5) {
          return {
            ...state,
            localLlmModel:
              !state.localLlmModel || state.localLlmModel === "qwen2.5:3b"
                ? "auto"
                : state.localLlmModel,
            seedVersion: 5,
          }
        }
        return state
      },
      partialize: (s) => ({
        theme: s.theme,
        language: s.language,
        sidebarCollapsed: s.sidebarCollapsed,
        currentWorkspaceId: s.currentWorkspaceId,
        aiMode: s.aiMode,
        defaultAiMode: s.defaultAiMode,
        webSearchEnabled: s.webSearchEnabled,
        confirmBeforeExternal: s.confirmBeforeExternal,
        localLlmModel: s.localLlmModel,
        embeddingModel: s.embeddingModel,
        vectorDb: s.vectorDb,
        storagePath: s.storagePath,
        workspaces: s.workspaces,
        notebooks: s.notebooks,
        documents: s.documents,
        notes: s.notes,
        savedSummaries: s.savedSummaries,
        conversations: s.conversations.map((conv) => ({
          ...conv,
          messages: conv.messages.map((msg) =>
            msg.imageDataUrl && msg.imageDataUrl.length > 120000
              ? { ...msg, imageDataUrl: undefined }
              : msg,
          ),
        })),
        researchProjects: s.researchProjects,
        quizzes: s.quizzes,
        flashcards: s.flashcards,
        flashcardDecks: s.flashcardDecks,
        studyTasks: s.studyTasks,
        activities: s.activities,
        seedVersion: s.seedVersion,
      }),
    },
  ),
)

registerSessionClearHandler(() => {
  useAppStore.getState().resetSessionData()
  useAppStore.persist.clearStorage()
})

export function buildUploadedDocument(
  file: File,
  workspaceId: string,
  notebookId: string | null,
): KnowledgeDocument {
  return {
    id: uid("doc"),
    workspaceId,
    notebookId,
    fileName: file.name,
    fileType: fileKindFromName(file.name),
    fileSize: file.size,
    status: "uploaded",
    createdAt: nowIso(),
    totalChunks: 0,
    pageCount: 0,
    extractedText: "",
    mock: true,
  }
}

export const MOCK_ANSWER: { content: string; citations: Citation[] } = {
  content: `## Tóm tắt

Hybrid RAG kết hợp **vector search** và **BM25**, rồi hợp nhất bằng RRF trước khi rerank.[1]

### Điểm khác biệt
- Dense: nắm ý, kể cả khi diễn đạt khác từ.
- Sparse: giữ từ khóa, tên riêng, mã kỹ thuật.[2]

Nếu không tìm thấy đoạn phù hợp trong kho, câu trả lời **không được coi là đã kiểm chứng**.`,
  citations: [
    {
      refId: 1,
      sourceId: "doc_hybrid_rag",
      documentId: "doc_hybrid_rag",
      documentName: "Hybrid-RAG-Survey.pdf",
      pageNumber: 3,
      chunkIndex: 4,
      snippet:
        "Hybrid Retrieval-Augmented Generation (Hybrid RAG) kết hợp hai kênh truy xuất.",
      sourceKind: "local",
      highlight: "kết hợp hai kênh truy xuất",
      isMock: true,
    },
    {
      refId: 2,
      sourceId: "doc_hybrid_rag",
      documentId: "doc_hybrid_rag",
      documentName: "Hybrid-RAG-Survey.pdf",
      pageNumber: 4,
      chunkIndex: 6,
      snippet:
        "Kênh sparse (BM25 / FTS5) khớp từ khóa chính xác, tên riêng, mã hiệu và thuật ngữ kỹ thuật.",
      sourceKind: "local",
      highlight: "khớp từ khóa chính xác",
      isMock: true,
    },
  ],
}
