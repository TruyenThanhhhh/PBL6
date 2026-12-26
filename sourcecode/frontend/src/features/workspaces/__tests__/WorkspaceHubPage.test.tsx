import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { WorkspaceHubPage } from "../WorkspaceHubPage"
import { useAppStore } from "@/store/app-store"
import type { Conversation, Workspace } from "@/types"

const mockNavigate = vi.fn()
const mockCreateQuickWorkspaceFlow = vi.fn()

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual<typeof import("react-router-dom")>("react-router-dom")
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  }
})

vi.mock("@/hooks/useSystemStatus", () => ({
  useSystemStatus: vi.fn(),
}))

vi.mock("@/hooks/useAuthSession", () => ({
  useAuthSession: () => ({
    user: { id: "u-1", name: "Minh", email: "minh@example.com" },
    authenticated: true,
  }),
}))

vi.mock("@/features/workspaces/workspace-utils", async () => {
  const actual = await vi.importActual<typeof import("@/features/workspaces/workspace-utils")>(
    "@/features/workspaces/workspace-utils",
  )
  return {
    ...actual,
    createQuickWorkspaceFlow: (...args: unknown[]) => mockCreateQuickWorkspaceFlow(...args),
  }
})

const ws1: Workspace = {
  id: "ws-1",
  name: "Kỹ thuật Phần mềm",
  description: "Tài liệu kiến trúc hệ thống và RAG",
  category: "Kỹ thuật",
  docCount: 3,
  conversationCount: 1,
  createdAt: "2026-12-20T10:00:00Z",
  updatedAt: "2026-12-25T10:00:00Z",
}

const ws2: Workspace = {
  id: "ws-2",
  name: "Tiếng Nhật JLPT N3",
  description: "Từ vựng và ngữ pháp Mimikara",
  category: "Ngoại ngữ",
  docCount: 2,
  conversationCount: 0,
  createdAt: "2026-12-19T10:00:00Z",
  updatedAt: "2026-12-24T10:00:00Z",
}

const conv1: Conversation = {
  id: "conv-1",
  workspaceId: "ws-1",
  notebookId: null,
  title: "Hỏi đáp RAG",
  updatedAt: "2026-12-25T10:00:00Z",
  messages: [],
}

describe("WorkspaceHubPage", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAppStore.setState({
      workspaces: [ws1, ws2],
      currentWorkspaceId: "ws-1",
      documents: [],
      conversations: [conv1],
      toasts: [],
      status: {
        backendOnline: false,
        ollamaRunning: false,
        ollamaModels: [],
        internetOnline: true,
        usingMock: true,
        message: "Offline test",
      },
    })
  })

  it("renders workspace list, user greeting, and aggregated document count", () => {
    render(
      <MemoryRouter>
        <WorkspaceHubPage />
      </MemoryRouter>,
    )

    expect(screen.getAllByText("Minh").length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText("Kỹ thuật Phần mềm")).toBeInTheDocument()
    expect(screen.getByText("Tiếng Nhật JLPT N3")).toBeInTheDocument()
    // Tổng tài liệu = 3 + 2 = 5
    expect(screen.getByText("5")).toBeInTheDocument()
  })

  it("navigates to existing conversation when entering a workspace with chat history", () => {
    render(
      <MemoryRouter>
        <WorkspaceHubPage />
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByText("Kỹ thuật Phần mềm"))

    expect(useAppStore.getState().currentWorkspaceId).toBe("ws-1")
    expect(mockNavigate).toHaveBeenCalledWith("/chat/conv-1")
  })

  it("navigates to /chat when entering a workspace with no conversations", () => {
    render(
      <MemoryRouter>
        <WorkspaceHubPage />
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByText("Tiếng Nhật JLPT N3"))

    expect(useAppStore.getState().currentWorkspaceId).toBe("ws-2")
    expect(mockNavigate).toHaveBeenCalledWith("/chat")
  })

  it("creates a quick workspace and navigates directly into it", async () => {
    const createdWs: Workspace = {
      id: "ws-new",
      name: "Không gian mới",
      description: "",
      createdAt: "2026-12-25T12:00:00Z",
      updatedAt: "2026-12-25T12:00:00Z",
    }
    mockCreateQuickWorkspaceFlow.mockResolvedValue(createdWs)

    render(
      <MemoryRouter>
        <WorkspaceHubPage />
      </MemoryRouter>,
    )

    const createBtn = screen.getByRole("button", { name: /Tạo Workspace mới/i })
    fireEvent.click(createBtn)

    await waitFor(() => {
      expect(mockCreateQuickWorkspaceFlow).toHaveBeenCalledWith(true)
      expect(useAppStore.getState().currentWorkspaceId).toBe("ws-new")
      expect(mockNavigate).toHaveBeenCalledWith("/chat")
    })
  })

  it("filters workspaces by search query and shows error toast if quick create fails", async () => {
    mockCreateQuickWorkspaceFlow.mockRejectedValue(new Error("Server unavailable"))

    render(
      <MemoryRouter>
        <WorkspaceHubPage />
      </MemoryRouter>,
    )

    const searchInput = screen.getByPlaceholderText("Tìm kiếm Workspace...")
    fireEvent.change(searchInput, { target: { value: "JLPT" } })

    expect(screen.getByText("Tiếng Nhật JLPT N3")).toBeInTheDocument()
    expect(screen.queryByText("Kỹ thuật Phần mềm")).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole("button", { name: /Tạo Workspace mới/i }))
    await waitFor(() => {
      expect(
        useAppStore.getState().toasts.some((t) => t.title === "Không thể tạo Workspace"),
      ).toBe(true)
    })
  })
})
