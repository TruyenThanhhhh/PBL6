import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { QuizSection } from "../QuizSection"
import { useAppStore } from "@/store/app-store"
import type { KnowledgeDocument, Quiz } from "@/types"

const mockGenerateStudyQuizAsync = vi.fn()

vi.mock("@/services/study-service", async () => {
  const actual = await vi.importActual<typeof import("@/services/study-service")>(
    "@/services/study-service",
  )
  return {
    ...actual,
    generateStudyQuizAsync: (...args: unknown[]) => mockGenerateStudyQuizAsync(...args),
  }
})

const sampleDoc: KnowledgeDocument = {
  id: "doc-1",
  workspaceId: "ws-1",
  notebookId: null,
  fileName: "giao_trinh_rag.pdf",
  fileType: "pdf",
  fileSize: 4096,
  status: "ready",
  createdAt: "2026-12-25T10:00:00Z",
  totalChunks: 10,
  pageCount: 5,
  extractedText: "",
  mock: false,
}

const sampleQuiz: Quiz = {
  id: "quiz-1",
  workspaceId: "ws-1",
  documentId: "doc-1",
  documentName: "giao_trinh_rag.pdf",
  title: "Quiz RAG cơ bản",
  difficulty: "medium",
  createdAt: "2026-12-25T10:00:00Z",
  submitted: false,
  answers: {},
  attempts: [],
  questions: [
    {
      id: "q-1",
      prompt: "FTS5 dùng thuật toán xếp hạng nào?",
      options: ["BM25", "K-Means", "PageRank", "PCA"],
      answerIndex: 0,
      explanation: "SQLite FTS5 tích hợp BM25.",
      citation: {
        documentId: "doc-1",
        documentName: "giao_trinh_rag.pdf",
        pageNumber: 2,
        chunkIndex: 1,
        snippet: "SQLite FTS5 tích hợp BM25 cho tìm kiếm từ khóa.",
      },
    },
    {
      id: "q-2",
      prompt: "Dense retrieval dùng biểu diễn gì?",
      options: ["Regex", "Vector Embedding", "CSV", "XML"],
      answerIndex: 1,
      explanation: "Dense retrieval mã hóa văn bản thành Vector Embedding.",
    },
  ],
}

describe("QuizSection", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAppStore.setState({ quizzes: [], toasts: [] })
  })

  it("passes selected difficulty, question count, and focus prompt to generateStudyQuizAsync", async () => {
    mockGenerateStudyQuizAsync.mockResolvedValue({ ...sampleQuiz, id: "quiz-new" })
    const onSelectQuizId = vi.fn()

    render(
      <MemoryRouter>
        <QuizSection
          workspaceId="ws-1"
          documents={[sampleDoc]}
          selectedDocId=""
          onSelectDocId={vi.fn()}
          quizzes={[]}
          activeQuizId={null}
          onSelectQuizId={onSelectQuizId}
          useBackendHistory={false}
        />
      </MemoryRouter>,
    )

    fireEvent.change(screen.getByLabelText("Chủ đề (không bắt buộc)"), {
      target: { value: "Hybrid RAG" },
    })
    fireEvent.change(screen.getByLabelText("Độ khó"), {
      target: { value: "hard" },
    })
    fireEvent.change(screen.getByLabelText("Số câu hỏi"), {
      target: { value: "5" },
    })

    fireEvent.click(screen.getByRole("button", { name: /Tạo Quiz AI/ }))

    await waitFor(() => {
      expect(mockGenerateStudyQuizAsync).toHaveBeenCalledTimes(1)
    })
    const [, diff, count, focus, signal] = mockGenerateStudyQuizAsync.mock.calls[0]
    expect(diff).toBe("hard")
    expect(count).toBe(5)
    expect(focus).toBe("Hybrid RAG")
    expect(signal).toBeInstanceOf(AbortSignal)
    expect(onSelectQuizId).toHaveBeenCalledWith("quiz-new")
  })

  it("aborts in-flight AbortController signal when clicking Hủy during generation", async () => {
    let capturedSignal: AbortSignal | undefined
    mockGenerateStudyQuizAsync.mockImplementation(
      (_ctx: unknown, _d: unknown, _c: unknown, _f: unknown, signal?: AbortSignal) => {
        capturedSignal = signal
        return new Promise((_resolve, reject) => {
          signal?.addEventListener("abort", () => {
            reject(new DOMException("Aborted", "AbortError"))
          })
        })
      },
    )

    render(
      <MemoryRouter>
        <QuizSection
          workspaceId="ws-1"
          documents={[sampleDoc]}
          selectedDocId=""
          onSelectDocId={vi.fn()}
          quizzes={[]}
          activeQuizId={null}
          onSelectQuizId={vi.fn()}
          useBackendHistory={false}
        />
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByRole("button", { name: /Tạo Quiz AI/ }))

    const cancelBtn = await screen.findByRole("button", { name: "Hủy" })
    expect(capturedSignal?.aborted).toBe(false)

    fireEvent.click(cancelBtn)

    expect(capturedSignal?.aborted).toBe(true)
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: "Hủy" })).not.toBeInTheDocument()
    })
  })

  it("grades submitted quiz accurately and displays score toast and explanations", async () => {
    const preAnsweredQuiz: Quiz = {
      ...sampleQuiz,
      answers: { "q-1": 0, "q-2": 0 }, // 1 đúng, 1 sai => 50%
    }
    useAppStore.setState({ quizzes: [preAnsweredQuiz] })

    const Wrapper = () => {
      const quizzes = useAppStore((s) => s.quizzes)
      return (
        <MemoryRouter>
          <QuizSection
            workspaceId="ws-1"
            documents={[sampleDoc]}
            selectedDocId=""
            onSelectDocId={vi.fn()}
            quizzes={quizzes}
            activeQuizId="quiz-1"
            onSelectQuizId={vi.fn()}
            useBackendHistory={false}
          />
        </MemoryRouter>
      )
    }

    render(<Wrapper />)

    fireEvent.click(screen.getByRole("button", { name: /Nộp bài/ }))

    await waitFor(() => {
      const updated = useAppStore.getState().quizzes.find((q) => q.id === "quiz-1")
      expect(updated?.submitted).toBe(true)
      expect(updated?.attempts?.[0]?.score).toBe(1)
      expect(updated?.attempts?.[0]?.percentage).toBe(50)
    })

    expect(
      useAppStore.getState().toasts.some((t) => t.title.includes("1/2 câu đúng (50%)")),
    ).toBe(true)
    expect(screen.getAllByText(/SQLite FTS5 tích hợp BM25/).length).toBeGreaterThanOrEqual(1)
  })

  it("shows only wrong questions when toggling review filter", () => {
    const submittedQuiz: Quiz = {
      ...sampleQuiz,
      submitted: true,
      answers: { "q-1": 0, "q-2": 0 },
      attempts: [
        {
          id: "att-1",
          submittedAt: "2026-12-25T10:05:00Z",
          score: 1,
          total: 2,
          percentage: 50,
          durationSeconds: 30,
          answers: { "q-1": 0, "q-2": 0 },
          wrongQuestionIds: ["q-2"],
        },
      ],
    }

    render(
      <MemoryRouter>
        <QuizSection
          workspaceId="ws-1"
          documents={[sampleDoc]}
          selectedDocId=""
          onSelectDocId={vi.fn()}
          quizzes={[submittedQuiz]}
          activeQuizId="quiz-1"
          onSelectQuizId={vi.fn()}
          useBackendHistory={false}
        />
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByRole("button", { name: /Câu sai \(1\)/i }))
    expect(screen.getByText("Dense retrieval dùng biểu diễn gì?")).toBeInTheDocument()
    expect(screen.queryByText("FTS5 dùng thuật toán xếp hạng nào?")).not.toBeInTheDocument()
  })

  it("resets answers and submitted status when retaking a quiz", async () => {
    const submittedQuiz: Quiz = {
      ...sampleQuiz,
      submitted: true,
      answers: { "q-1": 0, "q-2": 1 },
      attempts: [],
    }
    useAppStore.setState({ quizzes: [submittedQuiz] })

    const Wrapper = () => {
      const quizzes = useAppStore((s) => s.quizzes)
      return (
        <MemoryRouter>
          <QuizSection
            workspaceId="ws-1"
            documents={[sampleDoc]}
            selectedDocId=""
            onSelectDocId={vi.fn()}
            quizzes={quizzes}
            activeQuizId="quiz-1"
            onSelectQuizId={vi.fn()}
            useBackendHistory={false}
          />
        </MemoryRouter>
      )
    }

    render(<Wrapper />)
    fireEvent.click(screen.getAllByRole("button", { name: /^Làm lại$/ })[0])

    await waitFor(() => {
      const updated = useAppStore.getState().quizzes.find((q) => q.id === "quiz-1")
      expect(updated?.submitted).toBe(false)
      expect(updated?.answers).toEqual({})
    })
  })
})
