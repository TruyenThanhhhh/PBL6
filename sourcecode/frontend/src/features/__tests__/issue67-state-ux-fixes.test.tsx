import { StrictMode, act, useState } from "react"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { DocumentsPage } from "@/features/documents/DocumentsPage"
import { SourceViewerPage } from "@/features/source-viewer/SourceViewerPage"
import { QuizSection } from "@/features/study-tools/QuizSection"
import { CitationPanel } from "@/features/chat/CitationPanel"
import * as api from "@/services/api"
import { useAppStore } from "@/store/app-store"
import type { Citation, KnowledgeDocument, Quiz, Workspace } from "@/types"

const ws1: Workspace = {
  id: "ws_1",
  name: "Workspace 1",
  description: "",
  createdAt: "2026-12-27T00:00:00Z",
  updatedAt: "2026-12-27T00:00:00Z",
}

const ws2: Workspace = {
  id: "ws_2",
  name: "Workspace 2",
  description: "",
  createdAt: "2026-12-27T00:00:00Z",
  updatedAt: "2026-12-27T00:00:00Z",
}

const doc1: KnowledgeDocument = {
  id: "doc_1",
  workspaceId: "ws_1",
  notebookId: null,
  fileName: "tai-lieu-goc.pdf",
  fileType: "pdf",
  fileSize: 2048,
  status: "ready",
  createdAt: "2026-12-27T00:00:00Z",
  totalChunks: 2,
  pageCount: 1,
  extractedText: "Đoạn 1 rất dài để chia chunk.\n\nĐoạn 2 rất dài để chia chunk.",
  mock: false,
}

describe("Issue #67: State sync, QuizSection StrictMode timer, SourceViewer chunk scroll & CitationPanel", () => {
  beforeEach(() => {
    useAppStore.setState({
      workspaces: [ws1, ws2],
      currentWorkspaceId: "ws_1",
      documents: [doc1],
      notebooks: [],
      quizzes: [],
      conversations: [],
      toasts: [],
      activeCitation: null,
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
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it("DocumentsPage keeps local document when deleteDocumentApi fails and syncs rename via updateDocumentApi", async () => {
    vi.spyOn(api, "deleteDocumentApi").mockRejectedValue(new Error("500 Internal Server Error"))
    const updateSpy = vi.spyOn(api, "updateDocumentApi").mockResolvedValue({
      message: "OK",
      document: { id: "doc_1", file_name: "ten-moi.pdf", workspace_id: "ws_1" },
    })

    render(
      <MemoryRouter>
        <DocumentsPage />
      </MemoryRouter>,
    )

    // 1. Rename gọi updateDocumentApi và cập nhật store
    fireEvent.click(screen.getByText("tai-lieu-goc.pdf"))
    const input = screen.getByLabelText("Tên tài liệu") as HTMLInputElement
    fireEvent.change(input, { target: { value: "ten-moi.pdf" } })
    fireEvent.keyDown(input, { key: "Enter" })

    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith("doc_1", { fileName: "ten-moi.pdf" })
    })
    expect(useAppStore.getState().documents[0].fileName).toBe("ten-moi.pdf")

    // 2. Xóa thất bại ở backend -> KHÔNG xóa khỏi Zustand
    fireEvent.click(screen.getByRole("button", { name: /Thao tác/i }))
    fireEvent.click(screen.getByText("Xóa tài liệu"))
    fireEvent.click(screen.getByRole("button", { name: "Xóa" }))

    await waitFor(() => {
      expect(
        useAppStore.getState().toasts.some((t) => t.title.includes("Không thể xóa tài liệu")),
      ).toBe(true)
    })
    expect(useAppStore.getState().documents).toHaveLength(1)
  })

  it("QuizSection under StrictMode does not reset interval on answer click and auto-submits exactly once", async () => {
    vi.useFakeTimers()
    const setIntervalSpy = vi.spyOn(window, "setInterval")

    const timedQuiz: Quiz = {
      id: "quiz_timer_1",
      workspaceId: "ws_1",
      documentId: "doc_1",
      documentName: "tai-lieu-goc.pdf",
      title: "Quiz có đồng hồ",
      difficulty: "medium",
      timeLimitMinutes: 1 / 60, // không dùng trực tiếp khi đã active -> ta chọn mở quiz để kích secondsLeft = 3s
      questions: [
        {
          id: "q1",
          prompt: "Câu hỏi số 1?",
          options: ["Đáp án A", "Đáp án B", "Đáp án C", "Đáp án D"],
          answerIndex: 0,
          explanation: "Giải thích",
        },
      ],
      answers: {},
      submitted: false,
      attempts: [],
      createdAt: "2026-12-27T00:00:00Z",
    }
    // Đặt timeLimitMinutes = 3 / 60 -> 3 giây khi bấm mở bài Quiz
    timedQuiz.timeLimitMinutes = 3 / 60

    useAppStore.setState({ quizzes: [timedQuiz] })

    function QuizHarness() {
      const storeQuizzes = useAppStore((s) => s.quizzes)
      const [selectedId, setSelectedId] = useState<string | null>(null)
      return (
        <MemoryRouter>
          <QuizSection
            workspaceId="ws_1"
            documents={[doc1]}
            selectedDocId=""
            onSelectDocId={vi.fn()}
            useBackendHistory={false}
            quizzes={storeQuizzes}
            activeQuizId={selectedId}
            onSelectQuizId={setSelectedId}
          />
        </MemoryRouter>
      )
    }

    render(
      <StrictMode>
        <QuizHarness />
      </StrictMode>,
    )

    // Mở quiz để khởi tạo secondsLeft = 3
    fireEvent.click(screen.getByRole("button", { name: /Làm bài/i }))

    const intervalsBeforeClick = setIntervalSpy.mock.calls.length

    // Chọn đáp án -> interval KHÔNG được tạo mới lại
    fireEvent.click(screen.getByText("Đáp án A"))
    expect(setIntervalSpy.mock.calls.length).toBe(intervalsBeforeClick)

    // Cho đồng hồ chạy hết 3 giây -> tự động nộp bài CHÍNH XÁC 1 LẦN (kể cả dưới StrictMode)
    await act(async () => {
      vi.advanceTimersByTime(3500)
      await Promise.resolve()
    })

    const saved = useAppStore.getState().quizzes.find((q) => q.id === "quiz_timer_1")
    expect(saved?.submitted).toBe(true)
    expect(saved?.attempts).toHaveLength(1)
  })

  it("SourceViewerPage assigns chunk-card id to every chunk and scrolls when clicking non-target sidebar chunk", async () => {
    vi.spyOn(api, "fetchAllDocumentChunks").mockResolvedValue({
      document: {
        id: "doc_1",
        workspace_id: "ws_1",
        file_name: "tai-lieu-goc.pdf",
        file_type: "pdf",
        file_size: 2048,
        total_pages: 1,
        total_chunks: 2,
        status: "ready",
        created_at: "2026-12-27T00:00:00Z",
      },
      chunks: [
        {
          id: "c_0",
          document_id: "doc_1",
          workspace_id: "ws_1",
          chunk_index: 0,
          page_number: 1,
          token_count: 10,
          content: "Nội dung đoạn không phải target 0",
        },
        {
          id: "c_1",
          document_id: "doc_1",
          workspace_id: "ws_1",
          chunk_index: 1,
          page_number: 1,
          token_count: 10,
          content: "Nội dung đoạn cần cuộn tới 1",
        },
      ],
      total: 2,
      total_chunks: 2,
    })

    const scrollIntoViewMock = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoViewMock

    render(
      <MemoryRouter initialEntries={["/documents/doc_1"]}>
        <Routes>
          <Route path="/documents/:documentId" element={<SourceViewerPage />} />
        </Routes>
      </MemoryRouter>,
    )

    await waitFor(() => {
      expect(document.getElementById("chunk-card-c_1")).not.toBeNull()
    })

    vi.useFakeTimers()
    // Click chunk #1 trên sidebar
    const sidebarButtons = screen.getAllByRole("button", { name: /Chunk #1/i })
    fireEvent.click(sidebarButtons[0])
    act(() => {
      vi.advanceTimersByTime(150)
    })

    expect(scrollIntoViewMock).toHaveBeenCalled()
  })

  it("CitationPanel listens to studio-context-tab event and guards In-Place Reader against out-of-order responses", async () => {
    const citations: Citation[] = [
      {
        refId: 1,
        documentId: "doc_1",
        documentName: "tai-lieu-goc.pdf",
        pageNumber: 1,
        chunkIndex: 0,
        snippet: "Đoạn 1",
        sourceKind: "local",
      },
      {
        refId: 2,
        documentId: "doc_1",
        documentName: "tai-lieu-goc.pdf",
        pageNumber: 2,
        chunkIndex: 1,
        snippet: "Đoạn 2",
        sourceKind: "local",
      },
    ]

    let resolveFirst!: (val: api.DocumentChunksApiResponse) => void
    let firstSignal: AbortSignal | undefined

    vi.spyOn(api, "fetchDocumentChunks").mockImplementation((_docId, page, signal) => {
      if (page === 1) {
        firstSignal = signal
        return new Promise((resolve) => {
          resolveFirst = resolve
        })
      }
      return Promise.resolve({
        document: {
          id: "doc_1",
          workspace_id: "ws_1",
          file_name: "tai-lieu-goc.pdf",
          file_type: "pdf",
          file_size: 2048,
          total_pages: 2,
          total_chunks: 2,
          status: "ready",
          created_at: "2026-12-27T00:00:00Z",
        },
        chunks: [
          {
            id: "chunk_page_2",
            document_id: "doc_1",
            workspace_id: "ws_1",
            chunk_index: 1,
            page_number: 2,
            token_count: 10,
            content: "Nội dung MỚI của trang 2",
          },
        ],
        total: 1,
        total_chunks: 2,
      })
    })

    const onTabChange = vi.fn()
    const { rerender } = render(
      <MemoryRouter>
        <CitationPanel
          citations={citations}
          workspaceDocuments={[doc1]}
          activeTab="notes"
          onTabChange={onTabChange}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    )

    // 1. Sự kiện studio-context-tab phải chuyển tab về citations
    act(() => {
      window.dispatchEvent(new CustomEvent("studio-context-tab", { detail: "citations" }))
    })
    expect(onTabChange).toHaveBeenCalledWith("citations")

    // 2. Chuyển sang tab citations và bấm nhanh 2 nút "Xem ngữ cảnh trang" -> response trễ của click 1 không ghi đè click 2
    rerender(
      <MemoryRouter>
        <CitationPanel
          citations={citations}
          workspaceDocuments={[doc1]}
          activeTab="citations"
          onTabChange={onTabChange}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    )

    const readerBtns = screen.getAllByRole("button", { name: /Xem ngữ cảnh trang/i })
    fireEvent.click(readerBtns[0])
    fireEvent.click(readerBtns[1])

    await waitFor(() => {
      expect(screen.getByText("Nội dung MỚI của trang 2")).toBeInTheDocument()
    })
    expect(firstSignal?.aborted).toBe(true)

    // Giả lập response trễ của trang 1 trả về sau -> không được ghi đè trang 2
    await act(async () => {
      resolveFirst({
        document: {
          id: "doc_1",
          workspace_id: "ws_1",
          file_name: "tai-lieu-goc.pdf",
          file_type: "pdf",
          file_size: 2048,
          total_pages: 2,
          total_chunks: 2,
          status: "ready",
          created_at: "2026-12-27T00:00:00Z",
        },
        chunks: [
          {
            id: "chunk_page_1",
            document_id: "doc_1",
            workspace_id: "ws_1",
            chunk_index: 0,
            page_number: 1,
            token_count: 10,
            content: "Nội dung CŨ bị trễ của trang 1",
          },
        ],
        total: 1,
        total_chunks: 2,
      })
      await Promise.resolve()
    })

    expect(screen.getByText("Nội dung MỚI của trang 2")).toBeInTheDocument()
    expect(screen.queryByText("Nội dung CŨ bị trễ của trang 1")).toBeNull()
  })
})
