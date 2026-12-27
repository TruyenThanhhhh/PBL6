import { act } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { useAppStore } from "@/store/app-store"
import { useSystemStatus } from "@/hooks/useSystemStatus"
import { useChatSendQuery } from "@/features/chat/useChatSendQuery"
import { DocumentUploadPanel } from "@/features/documents/DocumentUploadPanel"
import { StudyToolsPage } from "@/features/study-tools/StudyToolsPage"
import * as api from "@/services/api"
import * as authService from "@/services/auth-service"
import * as chatService from "@/services/chat-service"
import * as studyService from "@/services/study-service"
import type { Conversation, KnowledgeDocument, Workspace } from "@/types"

function makeWorkspace(id: string, name: string): Workspace {
  return {
    id,
    name,
    description: "",
    createdAt: "2026-12-27T00:00:00Z",
    updatedAt: "2026-12-27T00:00:00Z",
  }
}

function makeDoc(id: string, workspaceId: string, fileName: string): KnowledgeDocument {
  return {
    id,
    workspaceId,
    notebookId: null,
    fileName,
    fileType: "pdf",
    fileSize: 1024,
    status: "ready",
    createdAt: "2026-12-27T00:00:00Z",
    totalChunks: 4,
    pageCount: 1,
    extractedText: `Nội dung ${fileName}`,
    mock: false,
  }
}

function makeConv(id: string, workspaceId: string, title: string): Conversation {
  return {
    id,
    workspaceId,
    title,
    updatedAt: "2026-12-27T00:00:00Z",
    messages: [],
  }
}

describe("Issue #65: Workspace race conditions & AbortController cleanup", () => {
  const wsA = makeWorkspace("ws_a", "Workspace A")
  const wsB = makeWorkspace("ws_b", "Workspace B")
  const docA = makeDoc("doc_a", "ws_a", "tai-lieu-A.pdf")
  const docB = makeDoc("doc_b", "ws_b", "tai-lieu-B.pdf")
  const convA = makeConv("conv_a", "ws_a", "Hội thoại A")
  const convB = makeConv("conv_b", "ws_b", "Hội thoại B")

  beforeEach(() => {
    useAppStore.setState({
      workspaces: [wsA, wsB],
      currentWorkspaceId: "ws_a",
      documents: [docA, docB],
      conversations: [convA, convB],
      researchProjects: [],
      studyTasks: [],
      notes: [],
      toasts: [],
      status: {
        backendOnline: true,
        ollamaRunning: true,
        ollamaModels: ["qwen2.5:3b"],
        internetOnline: true,
        usingMock: false,
        message: "OK",
      },
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("store replaceDocumentsFromBackend & replaceConversationsFromBackend merge by workspaceId without wiping other workspaces", () => {
    const newDocA = makeDoc("doc_a2", "ws_a", "moi-A.pdf")
    const newConvA = makeConv("conv_a2", "ws_a", "Hội thoại mới A")

    useAppStore.getState().replaceDocumentsFromBackend([newDocA], "ws_a")
    useAppStore.getState().replaceConversationsFromBackend([newConvA], "ws_a")

    const state = useAppStore.getState()
    expect(state.documents.map((d) => d.id)).toEqual(["doc_a2", "doc_b"])
    expect(state.conversations.map((c) => c.id)).toEqual(["conv_a2", "conv_b"])
  })

  it("useSystemStatus ignores late workspace A poll response after switching to workspace B", async () => {
    vi.spyOn(authService, "getAuthToken").mockReturnValue("tok-test")
    vi.spyOn(authService, "fetchCurrentSession").mockResolvedValue({
      id: "u1",
      email: "user@example.com",
      name: "User",
    } as never)
    vi.spyOn(api, "fetchSystemStatus").mockResolvedValue(useAppStore.getState().status)
    vi.spyOn(api, "fetchWorkspaces").mockResolvedValue([wsA, wsB])
    vi.spyOn(api, "fetchResearchProjectsApi").mockResolvedValue([])

    let resolveWsADocs!: (docs: KnowledgeDocument[]) => void
    let wsASignal: AbortSignal | undefined

    vi.spyOn(api, "fetchDocuments").mockImplementation((wsId, signal) => {
      if (wsId === "ws_a") {
        wsASignal = signal
        return new Promise<KnowledgeDocument[]>((resolve) => {
          resolveWsADocs = resolve
        })
      }
      return Promise.resolve([docB])
    })

    vi.spyOn(api, "fetchConversations").mockImplementation((wsId) =>
      Promise.resolve(wsId === "ws_a" ? [convA] : [convB]),
    )

    function PollHarness() {
      useSystemStatus()
      return null
    }

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <PollHarness />
      </QueryClientProvider>,
    )

    await waitFor(() => {
      expect(wsASignal).toBeDefined()
    })

    // Chuyển sang Workspace B trong lúc request của Workspace A vẫn đang chờ
    act(() => {
      useAppStore.getState().setCurrentWorkspace("ws_b")
    })

    await waitFor(() => {
      expect(wsASignal?.aborted).toBe(true)
    })

    // Giả lập response trễ của Workspace A trả về sau khi đã sang Workspace B
    await act(async () => {
      resolveWsADocs([makeDoc("stale_a", "ws_a", "stale.pdf")])
      await Promise.resolve()
    })

    // Dữ liệu Workspace B phải được giữ nguyên vẹn và stale_a không ghi đè
    const docs = useAppStore.getState().documents
    expect(docs.some((d) => d.id === "doc_b")).toBe(true)
    expect(docs.some((d) => d.id === "stale_a")).toBe(false)
  })

  it("useChatSendQuery passes scopedAttachedDocIds and aborts SSE stream cleanly on unmount without toast", async () => {
    let capturedSignal: AbortSignal | undefined
    let capturedDocIds: string[] | undefined
    let rejectStream!: (err: unknown) => void

    vi.spyOn(chatService, "sendChatMessageService").mockImplementation((opts) => {
      capturedSignal = opts.signal
      capturedDocIds = opts.attachedDocumentIds
      return new Promise((_, reject) => {
        rejectStream = reject
        opts.signal?.addEventListener("abort", () => {
          reject(new DOMException("Aborted", "AbortError"))
        })
      })
    })

    function ChatHookHarness() {
      const { sendQuery } = useChatSendQuery({
        currentWsId: "ws_a",
        conversation: convA,
        workspaceDocuments: [docA],
        selectedNotebookId: null,
        scopedAttachedDocIds: ["doc_a"],
        attachedImage: null,
        reasoningMode: "auto",
        aiMode: "local",
        localLlmModel: "qwen2.5:3b",
        backendOnline: true,
        webSearchEnabled: false,
        confirmBeforeExternal: false,
        onClearComposer: vi.fn(),
        onRenameConversation: vi.fn().mockResolvedValue(undefined),
      })
      return (
        <button type="button" onClick={() => void sendQuery("Tóm tắt tài liệu A")}>
          Send
        </button>
      )
    }

    const { unmount } = render(
      <MemoryRouter>
        <ChatHookHarness />
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByText("Send"))
    await waitFor(() => {
      expect(capturedSignal).toBeDefined()
    })
    expect(capturedDocIds).toEqual(["doc_a"])
    expect(capturedSignal?.aborted).toBe(false)

    // Unmount trong lúc SSE đang chạy -> phải abort ngay và không bật toast lỗi
    unmount()
    expect(capturedSignal?.aborted).toBe(true)

    await act(async () => {
      rejectStream(new DOMException("Aborted", "AbortError"))
      await Promise.resolve()
    })

    expect(useAppStore.getState().toasts).toHaveLength(0)
  })

  it("DocumentUploadPanel merges refreshed docs only for targetWorkspaceId and preserves other workspaces", async () => {
    const uploadedDocA = makeDoc("doc_a_new", "ws_a", "moi.txt")
    vi.spyOn(api, "uploadDocumentWithProgress").mockResolvedValue({
      document: { id: "doc_a_new", total_chunks: 2 },
      workspace: { id: "ws_a", name: "Workspace A" },
    })
    vi.spyOn(api, "fetchDocuments").mockResolvedValue([docA, uploadedDocA])

    const { container } = render(<DocumentUploadPanel targetWorkspaceId="ws_a" />)
    const input = container.querySelector("input[type='file']") as HTMLInputElement
    const file = new File(["Nội dung kiểm thử"], "moi.txt", { type: "text/plain" })
    fireEvent.change(input, { target: { files: [file] } })

    fireEvent.click(screen.getByRole("button", { name: /Tải lên \(1\)/i }))

    await waitFor(() => {
      expect(useAppStore.getState().documents.some((d) => d.id === "doc_a_new")).toBe(true)
    })
    // Tài liệu của Workspace B KHÔNG bị xóa khi upload vào Workspace A
    expect(useAppStore.getState().documents.some((d) => d.id === "doc_b")).toBe(true)
  })

  it("StudyToolsPage aborts in-flight Plan generation when switching workspace and prevents cross-workspace pollution", async () => {
    let capturedPlanSignal: AbortSignal | undefined
    let resolvePlan!: (res: { tasks: never[]; isMock: boolean }) => void

    vi.spyOn(studyService, "generateStudyPlanAsync").mockImplementation(
      (_ctx, _startDate, _daySpan, _focus, signal) => {
        capturedPlanSignal = signal
        return new Promise((resolve, reject) => {
          resolvePlan = resolve as typeof resolvePlan
          signal?.addEventListener("abort", () => {
            reject(new DOMException("Aborted", "AbortError"))
          })
        })
      },
    )

    render(
      <MemoryRouter initialEntries={["/study?tab=plan"]}>
        <StudyToolsPage />
      </MemoryRouter>,
    )

    const genButtons = screen.getAllByRole("button", { name: /Tạo lộ trình AI/i })
    fireEvent.click(genButtons[0])

    await waitFor(() => {
      expect(capturedPlanSignal).toBeDefined()
    })
    expect(capturedPlanSignal?.aborted).toBe(false)

    // Chuyển sang Workspace B trong khi lộ trình của Workspace A chưa trả về
    act(() => {
      useAppStore.getState().setCurrentWorkspace("ws_b")
    })

    await waitFor(() => {
      expect(capturedPlanSignal?.aborted).toBe(true)
    })

    await act(async () => {
      resolvePlan({ tasks: [], isMock: false })
      await Promise.resolve()
    })

    expect(useAppStore.getState().studyTasks).toHaveLength(0)
    expect(useAppStore.getState().toasts).toHaveLength(0)

    // P1: Nút Tạo lộ trình AI ở Workspace B KHÔNG bị kẹt trạng thái loading sau khi đổi workspace
    const buttonsInWsB = screen.getAllByRole("button", { name: /Tạo lộ trình AI/i })
    expect(buttonsInWsB[0]).not.toBeDisabled()
  })

  it("P2: useChatSendQuery resets busy on workspace switch and late-settling aborted request A does not clear busy of request B", async () => {
    let rejectA!: (err: unknown) => void
    let callCount = 0

    vi.spyOn(chatService, "sendChatMessageService").mockImplementation(() => {
      callCount += 1
      if (callCount === 1) {
        return new Promise((_, reject) => {
          rejectA = reject
        })
      }
      return new Promise(() => {})
    })

    function BusyHarness({ wsId }: { wsId: string }) {
      const { busy, sendQuery } = useChatSendQuery({
        currentWsId: wsId,
        conversation: wsId === "ws_a" ? convA : convB,
        workspaceDocuments: wsId === "ws_a" ? [docA] : [docB],
        selectedNotebookId: null,
        scopedAttachedDocIds: [],
        attachedImage: null,
        reasoningMode: "auto",
        aiMode: "local",
        localLlmModel: "qwen2.5:3b",
        backendOnline: true,
        webSearchEnabled: false,
        confirmBeforeExternal: false,
        onClearComposer: vi.fn(),
        onRenameConversation: vi.fn().mockResolvedValue(undefined),
      })
      return (
        <div>
          <span data-testid="busy-state">{String(busy)}</span>
          <button type="button" onClick={() => void sendQuery(`Hỏi ${wsId}`)}>
            Send
          </button>
        </div>
      )
    }

    const { rerender } = render(
      <MemoryRouter>
        <BusyHarness wsId="ws_a" />
      </MemoryRouter>,
    )

    // Bắt đầu stream A ở ws_a -> busy = true
    fireEvent.click(screen.getByText("Send"))
    await waitFor(() => {
      expect(screen.getByTestId("busy-state")).toHaveTextContent("true")
    })

    // Đổi sang ws_b -> busy tự reset về false để có thể gửi ngay stream B
    rerender(
      <MemoryRouter>
        <BusyHarness wsId="ws_b" />
      </MemoryRouter>,
    )
    expect(screen.getByTestId("busy-state")).toHaveTextContent("false")

    // Gửi stream B trước khi stream A kịp reject
    fireEvent.click(screen.getByText("Send"))
    await waitFor(() => {
      expect(screen.getByTestId("busy-state")).toHaveTextContent("true")
    })

    // Stream A reject trễ -> KHÔNG được làm mất trạng thái busy của stream B
    await act(async () => {
      rejectA(new DOMException("Aborted", "AbortError"))
      await Promise.resolve()
    })
    expect(screen.getByTestId("busy-state")).toHaveTextContent("true")
  })
})
