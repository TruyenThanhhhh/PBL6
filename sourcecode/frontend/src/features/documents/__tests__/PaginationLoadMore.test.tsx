import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ChatPage } from "@/features/chat/ChatPage"
import { DocumentsPage } from "@/features/documents/DocumentsPage"
import { clearSession, storeSession } from "@/services/auth-service"
import { useAppStore } from "@/store/app-store"

describe("Issue #44: Frontend pagination & Load more buttons", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    localStorage.clear()
    clearSession()
    storeSession({
      access_token: "test_token",
      token_type: "bearer",
      workspace_id: "ws_1",
      user: { id: "u1", email: "u1@example.com", name: "User 1" },
    })
    useAppStore.setState({
      currentWorkspaceId: "ws_1",
      workspaces: [
        {
          id: "ws_1",
          name: "Workspace 1",
          description: "",
          createdAt: "2026-12-26T00:00:00Z",
          updatedAt: "2026-12-26T00:00:00Z",
        },
      ],
      documents: [],
      conversations: [
        {
          id: "conv_1",
          workspaceId: "ws_1",
          title: "Long Chat",
          updatedAt: "2026-12-26T00:00:00Z",
          messages: [],
        },
      ],
      notebooks: [],
      notes: [],
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("DocumentsPage loads paginated documents and appends next page when clicking Tải thêm tài liệu", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/api/v1/workspaces/ws_1/documents") && url.includes("offset=0")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              documents: [
                { id: "d3", workspace_id: "ws_1", file_name: "doc_3.pdf", file_size: 100, status: "indexed", created_at: "2026-12-26T03:00:00Z", total_chunks: 2 },
                { id: "d2", workspace_id: "ws_1", file_name: "doc_2.pdf", file_size: 100, status: "indexed", created_at: "2026-12-26T02:00:00Z", total_chunks: 2 },
              ],
              total: 3,
              limit: 20,
              offset: 0,
              has_more: true,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        )
      }
      if (url.includes("/api/v1/workspaces/ws_1/documents") && url.includes("offset=2")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              documents: [
                { id: "d1", workspace_id: "ws_1", file_name: "doc_1.pdf", file_size: 100, status: "indexed", created_at: "2026-12-26T01:00:00Z", total_chunks: 2 },
              ],
              total: 3,
              limit: 20,
              offset: 2,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        )
      }
      return Promise.resolve(new Response("{}", { status: 200 }))
    })
    vi.stubGlobal("fetch", fetchMock)

    render(
      <MemoryRouter>
        <DocumentsPage />
      </MemoryRouter>,
    )

    expect(await screen.findByText("doc_3.pdf")).toBeInTheDocument()
    expect(screen.getByText("doc_2.pdf")).toBeInTheDocument()
    const loadMoreBtn = await screen.findByRole("button", { name: /Tải thêm tài liệu/i })
    expect(loadMoreBtn).toBeInTheDocument()

    fireEvent.click(loadMoreBtn)

    expect(await screen.findByText("doc_1.pdf")).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /Tải thêm tài liệu/i })).toBeNull()
    })
  })

  it("ChatPage loads newest messages and prepends older messages when clicking Tải thêm tin nhắn cũ hơn", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/api/v1/conversations/conv_1/messages") && url.includes("offset=0")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              messages: [
                { id: "m2", role: "user", content: "Tin nhắn mới số 2", createdAt: "2026-12-26T02:00:00Z", citations: [] },
                { id: "m3", role: "assistant", content: "Trả lời mới số 3", createdAt: "2026-12-26T03:00:00Z", citations: [] },
              ],
              total: 3,
              limit: 30,
              offset: 0,
              has_more: true,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        )
      }
      if (url.includes("/api/v1/conversations/conv_1/messages") && url.includes("offset=2")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              messages: [
                { id: "m1", role: "user", content: "Tin nhắn cũ số 1", createdAt: "2026-12-26T01:00:00Z", citations: [] },
              ],
              total: 3,
              limit: 30,
              offset: 2,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        )
      }
      return Promise.resolve(new Response("{}", { status: 200 }))
    })
    vi.stubGlobal("fetch", fetchMock)

    render(
      <MemoryRouter initialEntries={["/chat/conv_1"]}>
        <Routes>
          <Route path="/chat/:conversationId" element={<ChatPage />} />
        </Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByText("Tin nhắn mới số 2")).toBeInTheDocument()
    expect(screen.getByText("Trả lời mới số 3")).toBeInTheDocument()
    const loadOlderBtn = await screen.findByRole("button", { name: /Tải thêm tin nhắn cũ hơn/i })
    fireEvent.click(loadOlderBtn)

    expect(await screen.findByText("Tin nhắn cũ số 1")).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /Tải thêm tin nhắn cũ hơn/i })).toBeNull()
    })
    // Kiểm tra thứ tự tin nhắn sau khi prepend: m1 đứng trước m2, m3
    const conv = useAppStore.getState().conversations.find((c) => c.id === "conv_1")
    expect(conv?.messages.map((m) => m.id)).toEqual(["m1", "m2", "m3"])
  })
})
