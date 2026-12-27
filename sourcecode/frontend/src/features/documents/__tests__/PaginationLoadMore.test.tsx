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
      conversationMessagePagination: {},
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

  it("P1 #1 & P2 #1: ChatPage retains Load Older Messages button across unmount/remount and does not scroll to bottom on prepend", async () => {
    const scrollIntoViewMock = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoViewMock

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

    const { unmount } = render(
      <MemoryRouter initialEntries={["/chat/conv_1"]}>
        <Routes>
          <Route path="/chat/:conversationId" element={<ChatPage />} />
        </Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByRole("button", { name: /Tải thêm tin nhắn cũ hơn/i })).toBeInTheDocument()

    // Unmount (chuyển sang trang khác) rồi remount quay lại ChatPage
    unmount()
    scrollIntoViewMock.mockClear()

    render(
      <MemoryRouter initialEntries={["/chat/conv_1"]}>
        <Routes>
          <Route path="/chat/:conversationId" element={<ChatPage />} />
        </Routes>
      </MemoryRouter>,
    )

    // Nút "Tải thêm tin nhắn cũ hơn" PHẢI vẫn còn nhờ lưu metadata phân trang trong Zustand
    const loadOlderAfterRemount = await screen.findByRole("button", {
      name: /Tải thêm tin nhắn cũ hơn/i,
    })
    expect(loadOlderAfterRemount).toBeInTheDocument()

    scrollIntoViewMock.mockClear()
    fireEvent.click(loadOlderAfterRemount)
    expect(await screen.findByText("Tin nhắn cũ số 1")).toBeInTheDocument()
    // Prepend tin nhắn cũ KHÔNG được kéo cuộn người dùng ngược xuống đáy
    expect(scrollIntoViewMock).not.toHaveBeenCalled()
  })

  it("P1 #2 & P1 #3: DocumentsPage preserves global Zustand docs beyond page size and decrements offset after deletion", async () => {
    // Store toàn cục đang có 25 tài liệu (do useSystemStatus nạp cho Chat/Study)
    const preloaded25 = Array.from({ length: 25 }, (_, i) => ({
      id: `pre_${i + 1}`,
      workspaceId: "ws_1",
      notebookId: null,
      fileName: `pre_${i + 1}.pdf`,
      fileType: "pdf" as const,
      fileSize: 100,
      status: "ready" as const,
      createdAt: `2026-12-26T00:${String(i).padStart(2, "0")}:00Z`,
      totalChunks: 1,
      pageCount: 1,
      extractedText: "",
      mock: false,
    }))
    useAppStore.setState({ documents: preloaded25 })

    const requestedUrls: string[] = []
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      requestedUrls.push(`${init?.method ?? "GET"} ${url}`)
      if (init?.method === "DELETE") {
        return Promise.resolve(new Response(JSON.stringify({ message: "Deleted" }), { status: 200 }))
      }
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
      if (url.includes("/api/v1/workspaces/ws_1/documents") && url.includes("offset=1")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              documents: [
                { id: "d1", workspace_id: "ws_1", file_name: "doc_1.pdf", file_size: 100, status: "indexed", created_at: "2026-12-26T01:00:00Z", total_chunks: 2 },
              ],
              total: 2,
              limit: 20,
              offset: 1,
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
    // P1 #2: Global store KHÔNG bị cắt cụt xuống 2 tài liệu của trang 1 (vẫn còn đủ 25 tài liệu cũ + 2 tài liệu mới)
    expect(useAppStore.getState().documents.length).toBeGreaterThanOrEqual(25)

    // P1 #3: Xóa doc_3.pdf -> offset giảm từ 2 xuống 1, bấm Tải thêm phải gọi offset=1 để không bỏ sót doc_1.pdf
    fireEvent.click(screen.getByRole("button", { name: "Thao tác với doc_3.pdf" }))
    fireEvent.click(screen.getByText("Xóa tài liệu"))
    fireEvent.click(screen.getByRole("button", { name: "Xóa" }))

    await waitFor(() => {
      expect(screen.queryByText("doc_3.pdf")).toBeNull()
    })

    const loadMoreBtn = await screen.findByRole("button", { name: /Tải thêm tài liệu/i })
    fireEvent.click(loadMoreBtn)

    expect(await screen.findByText("doc_1.pdf")).toBeInTheDocument()
    expect(requestedUrls.some((u) => u.includes("offset=1"))).toBe(true)
  })
})
