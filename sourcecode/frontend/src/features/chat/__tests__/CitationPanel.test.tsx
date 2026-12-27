import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { CitationPanel } from "../CitationPanel"
import { useAppStore } from "@/store/app-store"
import type { Citation, KnowledgeDocument } from "@/types"

const mockFetchDocumentChunks = vi.fn()

vi.mock("@/services/api", async () => {
  const actual = await vi.importActual<typeof import("@/services/api")>("@/services/api")
  return {
    ...actual,
    fetchDocumentChunks: (...args: unknown[]) => mockFetchDocumentChunks(...args),
  }
})

const sampleDoc: KnowledgeDocument = {
  id: "doc-1",
  workspaceId: "ws-1",
  notebookId: null,
  fileName: "thong_tu_104.pdf",
  fileType: "pdf",
  fileSize: 2048,
  status: "ready",
  createdAt: "2026-12-25T10:00:00Z",
  totalChunks: 2,
  pageCount: 2,
  extractedText: "",
  mock: false,
}

const sampleCitation: Citation = {
  refId: 1,
  documentId: "doc-1",
  documentName: "thong_tu_104.pdf",
  pageNumber: 2,
  chunkIndex: 1,
  snippet: "Mức phạt tối đa áp dụng cho hành vi vi phạm là 50 triệu đồng.",
  fullText: "Điều 12. Mức phạt tối đa áp dụng cho hành vi vi phạm là 50 triệu đồng.",
  sourceKind: "local",
}

describe("CitationPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAppStore.setState({ activeCitation: null, toasts: [] })
  })

  it("renders empty state when citations array is empty", () => {
    render(
      <MemoryRouter>
        <CitationPanel
          citations={[]}
          workspaceDocuments={[sampleDoc]}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    )

    expect(screen.getByText("Chưa có đoạn trích dẫn")).toBeInTheDocument()
  })

  it("switches between Trích dẫn and Ghi chú tabs and triggers onClose", () => {
    const onClose = vi.fn()
    render(
      <MemoryRouter>
        <CitationPanel
          citations={[sampleCitation]}
          workspaceDocuments={[sampleDoc]}
          notes={[]}
          onClose={onClose}
        />
      </MemoryRouter>,
    )

    expect(screen.getByText("Trích dẫn (1)")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: /Ghi chú \(0\)/ }))
    expect(screen.getByText(/Chưa có ghi chú/i)).toBeInTheDocument()

    fireEvent.click(screen.getByRole("button", { name: "Đóng bảng bằng chứng" }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it("opens In-Place Context Reader Drawer and highlights matching snippet inline with <mark>", async () => {
    mockFetchDocumentChunks.mockResolvedValue({
      document: {
        id: "doc-1",
        workspace_id: "ws-1",
        file_name: "thong_tu_104.pdf",
        file_type: "pdf",
        file_size: 2048,
        total_pages: 2,
        total_chunks: 2,
        status: "indexed",
        created_at: "2026-12-25T10:00:00Z",
      },
      chunks: [
        {
          id: "c-1",
          document_id: "doc-1",
          workspace_id: "ws-1",
          chunk_index: 1,
          page_number: 2,
          token_count: 30,
          content:
            "Điều 12 quy định chi tiết: Mức phạt tối đa áp dụng cho hành vi vi phạm là 50 triệu đồng. Áp dụng từ năm 2008.",
        },
      ],
      total: 1,
      total_chunks: 2,
    })

    const { container } = render(
      <MemoryRouter>
        <CitationPanel
          citations={[sampleCitation]}
          workspaceDocuments={[sampleDoc]}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByRole("button", { name: /Xem ngữ cảnh trang/ }))

    await waitFor(() => {
      const mark = container.querySelector("mark")
      expect(mark).not.toBeNull()
      expect(mark?.textContent).toContain("Mức phạt tối đa áp dụng cho hành vi vi phạm là 50 triệu đồng.")
    })
  })

  it("falls back cleanly without <mark> when snippet does not match chunk text", async () => {
    mockFetchDocumentChunks.mockResolvedValue({
      document: { id: "doc-1", file_name: "thong_tu_104.pdf" },
      chunks: [
        {
          id: "c-1",
          document_id: "doc-1",
          workspace_id: "ws-1",
          chunk_index: 1,
          page_number: 2,
          token_count: 20,
          content: "Đoạn nội dung hoàn toàn khác không khớp snippet.",
        },
      ],
      total: 1,
      total_chunks: 1,
    })

    const { container } = render(
      <MemoryRouter>
        <CitationPanel
          citations={[sampleCitation]}
          workspaceDocuments={[sampleDoc]}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByRole("button", { name: /Xem ngữ cảnh trang/ }))

    await waitFor(() => {
      expect(screen.getByText(/Đoạn nội dung hoàn toàn khác/)).toBeInTheDocument()
    })
    expect(container.querySelector("mark")).toBeNull()
  })

  it("invokes window.speechSynthesis.speak and toggles cancel on Audio Overview button", () => {
    const speakMock = vi.fn()
    const cancelMock = vi.fn()
    class FakeUtterance {
      text: string
      lang = ""
      rate = 1
      onend: (() => void) | null = null
      onerror: (() => void) | null = null
      constructor(t: string) {
        this.text = t
      }
    }

    Object.defineProperty(window, "speechSynthesis", {
      configurable: true,
      value: { speak: speakMock, cancel: cancelMock },
    })
    ;(globalThis as unknown as { SpeechSynthesisUtterance: typeof FakeUtterance }).SpeechSynthesisUtterance =
      FakeUtterance

    render(
      <MemoryRouter>
        <CitationPanel
          citations={[sampleCitation]}
          workspaceDocuments={[sampleDoc]}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    )

    const speakBtn = screen.getByTitle("Nghe đọc đoạn trích dẫn (Offline)")
    fireEvent.click(speakBtn)

    expect(speakMock).toHaveBeenCalledTimes(1)
    const utterArg = speakMock.mock.calls[0][0] as FakeUtterance
    expect(utterArg.lang).toBe("vi-VN")
    expect(utterArg.text).toContain("50 triệu đồng")

    const stopBtn = screen.getByTitle("Dừng đọc")
    fireEvent.click(stopBtn)
    expect(cancelMock).toHaveBeenCalled()
  })

  it("shows warning toast when speechSynthesis is unavailable", () => {
    const orig = Object.getOwnPropertyDescriptor(window, "speechSynthesis")
    // @ts-expect-error simulating missing browser API
    delete window.speechSynthesis

    render(
      <MemoryRouter>
        <CitationPanel
          citations={[sampleCitation]}
          workspaceDocuments={[sampleDoc]}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByTitle("Nghe đọc đoạn trích dẫn (Offline)"))
    expect(useAppStore.getState().toasts.some((t) => t.title.includes("chưa hỗ trợ đọc giọng nói"))).toBe(true)

    if (orig) Object.defineProperty(window, "speechSynthesis", orig)
  })
})
