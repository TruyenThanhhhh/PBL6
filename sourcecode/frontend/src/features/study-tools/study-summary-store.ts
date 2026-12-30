import { create } from "zustand"
import { registerSessionClearHandler } from "@/services/auth-service"
import { generateStudySummaryAsync, type StudySourceContext } from "@/services/study-service"
import type { SavedSummary } from "@/types"

export interface WorkspaceSummaryRuntime {
  markdown: string | null
  title: string
  isMock: boolean
  focusPrompt: string
  documentId: string | null
  documentName: string | null
  savedSummaryId: string | null
  isGenerating: boolean
}

export const EMPTY_SUMMARY_RUNTIME: WorkspaceSummaryRuntime = {
  markdown: null,
  title: "",
  isMock: false,
  focusPrompt: "",
  documentId: null,
  documentName: null,
  savedSummaryId: null,
  isGenerating: false,
}

type ToastPayload = {
  title: string
  description?: string
  tone: "info" | "success" | "warning" | "error"
}

const controllersByWs = new Map<string, AbortController>()

interface StudySummaryStoreState {
  byWorkspace: Record<string, WorkspaceSummaryRuntime>
  startSummaryGeneration: (params: {
    workspaceId: string
    sourceContext: StudySourceContext
    focusPrompt: string
    onToast?: (payload: ToastPayload) => void
  }) => Promise<void>
  cancelSummaryGeneration: (workspaceId: string) => void
  setSummaryFocusPrompt: (workspaceId: string, focusPrompt: string) => void
  openSavedSummary: (workspaceId: string, item: SavedSummary) => void
  markSummarySaved: (workspaceId: string, savedId: string | null) => void
  clearWorkspaceSummary: (workspaceId: string) => void
  resetAll: () => void
}

function getRuntime(
  byWorkspace: Record<string, WorkspaceSummaryRuntime>,
  workspaceId: string,
): WorkspaceSummaryRuntime {
  return byWorkspace[workspaceId] ?? EMPTY_SUMMARY_RUNTIME
}

export const useStudySummaryStore = create<StudySummaryStoreState>()((set, get) => ({
  byWorkspace: {},

  startSummaryGeneration: async ({ workspaceId, sourceContext, focusPrompt, onToast }) => {
    controllersByWs.get(workspaceId)?.abort()
    const controller = new AbortController()
    controllersByWs.set(workspaceId, controller)

    const reqDocId = sourceContext.document?.id ?? null
    const reqDocName = sourceContext.document?.fileName ?? null
    const reqFocus = focusPrompt.trim()

    set((state) => ({
      byWorkspace: {
        ...state.byWorkspace,
        [workspaceId]: {
          ...getRuntime(state.byWorkspace, workspaceId),
          isGenerating: true,
          savedSummaryId: null,
          documentId: reqDocId,
          documentName: reqDocName,
          focusPrompt,
        },
      },
    }))

    try {
      const res = await generateStudySummaryAsync(
        sourceContext,
        focusPrompt,
        controller.signal,
        (partialMarkdown, streamingTitle) => {
          if (controller.signal.aborted || controllersByWs.get(workspaceId) !== controller) return
          set((state) => ({
            byWorkspace: {
              ...state.byWorkspace,
              [workspaceId]: {
                ...getRuntime(state.byWorkspace, workspaceId),
                markdown: partialMarkdown,
                title: streamingTitle,
                isMock: false,
                documentId: reqDocId,
                documentName: reqDocName,
                focusPrompt: reqFocus,
              },
            },
          }))
        },
      )
      if (controller.signal.aborted || controllersByWs.get(workspaceId) !== controller) return
      set((state) => ({
        byWorkspace: {
          ...state.byWorkspace,
          [workspaceId]: {
            ...getRuntime(state.byWorkspace, workspaceId),
            markdown: res.markdown,
            title: res.title,
            isMock: res.isMock,
            documentId: reqDocId,
            documentName: reqDocName,
            focusPrompt: reqFocus,
          },
        },
      }))
      onToast?.({
        title: res.isMock
          ? "Đã tạo bản tóm tắt (Mô phỏng)"
          : "Đã tạo bản tóm tắt bằng AI thành công",
        description: res.isMock
          ? res.error || "Dịch vụ AI cục bộ chưa chạy."
          : "Nội dung đã được AI đọc hiểu và tổng hợp.",
        tone: res.isMock ? (res.error ? "warning" : "info") : "success",
      })
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return
      }
      if (controllersByWs.get(workspaceId) === controller) {
        onToast?.({ title: "Không thể tạo tóm tắt", tone: "error" })
      }
    } finally {
      if (controllersByWs.get(workspaceId) === controller) {
        controllersByWs.delete(workspaceId)
        set((state) => ({
          byWorkspace: {
            ...state.byWorkspace,
            [workspaceId]: {
              ...getRuntime(state.byWorkspace, workspaceId),
              isGenerating: false,
            },
          },
        }))
      }
    }
  },

  cancelSummaryGeneration: (workspaceId) => {
    const controller = controllersByWs.get(workspaceId)
    if (!controller) return
    controller.abort()
    controllersByWs.delete(workspaceId)
    set((state) => ({
      byWorkspace: {
        ...state.byWorkspace,
        [workspaceId]: {
          ...getRuntime(state.byWorkspace, workspaceId),
          isGenerating: false,
        },
      },
    }))
  },

  setSummaryFocusPrompt: (workspaceId, focusPrompt) => {
    set((state) => ({
      byWorkspace: {
        ...state.byWorkspace,
        [workspaceId]: {
          ...getRuntime(state.byWorkspace, workspaceId),
          focusPrompt,
          markdown: null,
          title: "",
          isMock: false,
          savedSummaryId: null,
        },
      },
    }))
  },

  openSavedSummary: (workspaceId, item) => {
    controllersByWs.get(workspaceId)?.abort()
    controllersByWs.delete(workspaceId)
    set((state) => ({
      byWorkspace: {
        ...state.byWorkspace,
        [workspaceId]: {
          markdown: item.markdown,
          title: item.title,
          isMock: item.isMock,
          focusPrompt: item.focusPrompt ?? "",
          documentId: item.documentId,
          documentName: item.documentName ?? null,
          savedSummaryId: item.id,
          isGenerating: false,
        },
      },
    }))
  },

  markSummarySaved: (workspaceId, savedId) => {
    set((state) => ({
      byWorkspace: {
        ...state.byWorkspace,
        [workspaceId]: {
          ...getRuntime(state.byWorkspace, workspaceId),
          savedSummaryId: savedId,
        },
      },
    }))
  },

  clearWorkspaceSummary: (workspaceId) => {
    controllersByWs.get(workspaceId)?.abort()
    controllersByWs.delete(workspaceId)
    const cur = get().byWorkspace[workspaceId]
    set((state) => ({
      byWorkspace: {
        ...state.byWorkspace,
        [workspaceId]: {
          ...EMPTY_SUMMARY_RUNTIME,
          focusPrompt: cur?.focusPrompt ?? "",
        },
      },
    }))
  },

  resetAll: () => {
    controllersByWs.forEach((ctrl) => ctrl.abort())
    controllersByWs.clear()
    set({ byWorkspace: {} })
  },
}))

registerSessionClearHandler(() => {
  useStudySummaryStore.getState().resetAll()
})
