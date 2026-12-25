import type { StudyArtifactRecord } from "@/services/api"
import type { Quiz, QuizAttempt, QuizQuestion } from "@/types"
import { nowIso } from "@/utils/format"

export const LETTERS = ["A", "B", "C", "D", "E"]

export const DIFFICULTY_LABEL: Record<Quiz["difficulty"], string> = {
  easy: "Dễ",
  medium: "Vừa",
  hard: "Khó",
}

export interface QuizDrillState {
  quizId: string
  questions: QuizQuestion[]
  answers: Record<string, number>
  submitted: boolean
}

export function formatDuration(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds))
  const m = Math.floor(safe / 60)
  const s = safe % 60
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`
}

export function mapArtifactToQuiz(record: StudyArtifactRecord): Quiz | null {
  if (record.artifact_type !== "quiz") return null
  const data = (record.data ?? {}) as Record<string, unknown>
  const rawQuestions = Array.isArray(data.questions) ? (data.questions as QuizQuestion[]) : []
  if (rawQuestions.length === 0) return null

  const diffRaw = String(data.difficulty ?? "medium")
  const difficulty: Quiz["difficulty"] =
    diffRaw === "easy" || diffRaw === "hard" ? diffRaw : "medium"
  const attempts = Array.isArray(data.attempts) ? (data.attempts as QuizAttempt[]) : []
  const answers =
    data.answers && typeof data.answers === "object"
      ? (data.answers as Record<string, number>)
      : {}

  return {
    id: record.id,
    workspaceId: record.workspace_id,
    documentId: record.document_id ?? null,
    documentName: typeof data.documentName === "string" ? data.documentName : null,
    focusPrompt: typeof data.focusPrompt === "string" ? data.focusPrompt : undefined,
    title: record.title || "Bài kiểm tra Quiz",
    difficulty,
    questions: rawQuestions,
    answers,
    submitted: Boolean(data.submitted),
    timeLimitMinutes:
      typeof data.timeLimitMinutes === "number" ? data.timeLimitMinutes : null,
    createdAt: record.created_at || nowIso(),
    attempts,
    isMock: Boolean(data.isMock),
  }
}

export function buildQuizArtifactPayload(quiz: Quiz) {
  return {
    documentName: quiz.documentName ?? null,
    focusPrompt: quiz.focusPrompt ?? "",
    difficulty: quiz.difficulty,
    questions: quiz.questions,
    answers: quiz.answers,
    submitted: quiz.submitted,
    timeLimitMinutes: quiz.timeLimitMinutes ?? null,
    attempts: quiz.attempts ?? [],
    isMock: Boolean(quiz.isMock),
  }
}

export function buildWeakTopicsPrompt(wrongQuestions: QuizQuestion[]): string {
  const snippet = wrongQuestions
    .slice(0, 3)
    .map((q) => q.prompt.replace(/[?？]+$/g, "").trim())
    .filter(Boolean)
    .join("; ")
  return snippet.slice(0, 140)
}
