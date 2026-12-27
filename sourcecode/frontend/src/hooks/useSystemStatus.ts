import { useEffect } from "react"
import { useQuery } from "@tanstack/react-query"
import {
  fetchConversations,
  fetchDocuments,
  fetchResearchProjectsApi,
  fetchSystemStatus,
  fetchWorkspaces,
} from "@/services/api"
import { fetchCurrentSession, getAuthToken } from "@/services/auth-service"
import { useAppStore } from "@/store/app-store"

export function useSystemStatus() {
  const setStatus = useAppStore((s) => s.setStatus)
  const replaceWorkspaces = useAppStore((s) => s.replaceWorkspacesFromBackend)
  const replaceDocs = useAppStore((s) => s.replaceDocumentsFromBackend)
  const replaceConversations = useAppStore((s) => s.replaceConversationsFromBackend)
  const replaceResearch = useAppStore((s) => s.replaceResearchFromBackend)
  const setCurrent = useAppStore((s) => s.setCurrentWorkspace)
  const currentWorkspaceId = useAppStore((s) => s.currentWorkspaceId)
  const workspaces = useAppStore((s) => s.workspaces)
  const backendOnline = useAppStore((s) => s.status.backendOnline)
  const usingMock = useAppStore((s) => s.status.usingMock)
  const hasAuthToken = Boolean(getAuthToken())

  useEffect(() => {
    const syncNet = () => {
      const prev = useAppStore.getState().status
      setStatus({ ...prev, internetOnline: navigator.onLine })
    }
    window.addEventListener("online", syncNet)
    window.addEventListener("offline", syncNet)
    return () => {
      window.removeEventListener("online", syncNet)
      window.removeEventListener("offline", syncNet)
    }
  }, [setStatus])

  const systemStatusQuery = useQuery({
    queryKey: ["system-status", hasAuthToken],
    queryFn: async () => {
      try {
        const status = await fetchSystemStatus()
        if (!getAuthToken()) {
          setStatus({
            ...status,
            usingMock: true,
            message: "Chưa đăng nhập — đang hiển thị dữ liệu mô phỏng.",
          })
          return status
        }
        const session = await fetchCurrentSession()
        if (!session) {
          setStatus({
            ...status,
            usingMock: true,
            message: "Phiên đăng nhập đã hết hạn — vui lòng đăng nhập lại.",
          })
          return status
        }
        setStatus(status)
        const ws = await fetchWorkspaces()
        replaceWorkspaces(ws)
        const latestCurrent = useAppStore.getState().currentWorkspaceId
        const target = ws.find((w) => w.id === latestCurrent)?.id ?? ws[0]?.id
        if (target && !ws.some((w) => w.id === latestCurrent)) {
          setCurrent(target)
        }
        return status
      } catch {
        setStatus({
          backendOnline: false,
          ollamaRunning: false,
          ollamaModels: [],
          internetOnline: navigator.onLine,
          usingMock: true,
          message: "Không kết nối được backend. Đang dùng dữ liệu mô phỏng.",
        })
        return null
      }
    },
    refetchInterval: 20000,
  })

  const activeWorkspaceId =
    workspaces.find((w) => w.id === currentWorkspaceId)?.id ?? workspaces[0]?.id ?? ""
  const canSyncWorkspace = Boolean(
    hasAuthToken && backendOnline && !usingMock && activeWorkspaceId,
  )

  useQuery({
    queryKey: ["workspace-documents", activeWorkspaceId],
    enabled: canSyncWorkspace,
    queryFn: async ({ signal }) => {
      const wsId = activeWorkspaceId
      const docs = await fetchDocuments(wsId, signal)
      if (signal.aborted || useAppStore.getState().currentWorkspaceId !== wsId) {
        return docs
      }
      replaceDocs(docs, wsId)
      return docs
    },
    refetchInterval: 20000,
  })

  useQuery({
    queryKey: ["workspace-conversations", activeWorkspaceId],
    enabled: canSyncWorkspace,
    queryFn: async ({ signal }) => {
      const wsId = activeWorkspaceId
      const [convs, resProjects] = await Promise.all([
        fetchConversations(wsId, signal),
        fetchResearchProjectsApi(wsId, signal).catch(() => []),
      ])
      if (signal.aborted || useAppStore.getState().currentWorkspaceId !== wsId) {
        return convs
      }
      replaceConversations(convs, wsId)
      replaceResearch(wsId, resProjects)
      return convs
    },
    refetchInterval: 20000,
  })

  return systemStatusQuery
}
