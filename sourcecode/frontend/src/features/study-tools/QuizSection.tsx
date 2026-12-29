import { useEffect, useMemo, useRef, useState } from "react"
import {
  deleteStudyArtifactApi,
  fetchStudyArtifactsApi,
  saveStudyArtifactApi,
  updateStudyArtifactApi,
} from "@/services/api"
import { generateStudyQuizAsync, type StudySourceContext } from "@/services/study-service"
import { useAppStore } from "@/store/app-store"
import { nowIso, uid } from "@/utils/format"
import type { KnowledgeDocument, Quiz, QuizAttempt } from "@/types"
import {
  buildQuizArtifactPayload,
  mapArtifactToQuiz,
  type QuizDrillState,
} from "./quiz/quiz-utils"
import { QuizDrillView } from "./quiz/QuizDrillView"
import { QuizActiveView } from "./quiz/QuizActiveView"
import { QuizListView } from "./quiz/QuizListView"

export function QuizSection({
  workspaceId,
  documents,
  selectedDocId,
  onSelectDocId,
  quizzes,
  activeQuizId,
  onSelectQuizId,
  useBackendHistory,
}: {
  workspaceId: string
  documents: KnowledgeDocument[]
  selectedDocId: string
  onSelectDocId: (docId: string) => void
  quizzes: Quiz[]
  activeQuizId: string | null
  onSelectQuizId: (id: string | null) => void
  useBackendHistory: boolean
}) {
  const upsertQuiz = useAppStore((s) => s.upsertQuiz)
  const deleteQuiz = useAppStore((s) => s.deleteQuiz)
  const replaceWorkspaceQuizzes = useAppStore((s) => s.replaceWorkspaceQuizzes)
  const toast = useAppStore((s) => s.toast)

  // Form tạo Quiz
  const [focusPrompt, setFocusPrompt] = useState("")
  const [difficulty, setDifficulty] = useState<"easy" | "medium" | "hard">("medium")
  const [questionCount, setQuestionCount] = useState<number>(10)
  const [timeLimitMinutes, setTimeLimitMinutes] = useState<number>(0)
  const [isGenerating, setIsGenerating] = useState(false)
  const [streamProgress, setStreamProgress] = useState<{
    label: string
    completed: number
    total: number
  } | null>(null)
  const quizAbortRef = useRef<AbortController | null>(null)

  // Danh sách bộ đề
  const [listFilter, setListFilter] = useState<"all" | "todo" | "done">("all")
  const [quizToDelete, setQuizToDelete] = useState<Quiz | null>(null)

  // Chế độ làm bài / xem kết quả
  const [displayMode, setDisplayMode] = useState<"single" | "all">("single")
  const [currentIdx, setCurrentIdx] = useState(0)
  const [reviewFilter, setReviewFilter] = useState<"all" | "wrong">("all")
  const [inspectAttemptId, setInspectAttemptId] = useState<string | null>(null)
  const [showAttemptHistory, setShowAttemptHistory] = useState(false)

  // Timer làm bài
  const [secondsLeft, setSecondsLeft] = useState<number | null>(null)
  const [elapsedSeconds, setElapsedSeconds] = useState(0)

  // Chế độ luyện lại câu sai (không sửa đề gốc)
  const [drillState, setDrillState] = useState<QuizDrillState | null>(null)

  useEffect(() => {
    return () => {
      quizAbortRef.current?.abort()
    }
  }, [])

  // Đồng bộ lịch sử bộ Quiz từ SQLite khi đăng nhập
  useEffect(() => {
    if (!useBackendHistory) return
    let active = true
    fetchStudyArtifactsApi(workspaceId, "quiz")
      .then((res) => {
        if (!active) return
        const mapped = (res.artifacts ?? [])
          .map(mapArtifactToQuiz)
          .filter((item): item is Quiz => item !== null)
        replaceWorkspaceQuizzes(workspaceId, mapped)
      })
      .catch(() => {
        // Giữ nguyên state hiện có nếu mạng tạm lỗi
      })
    return () => {
      active = false
    }
  }, [workspaceId, useBackendHistory, replaceWorkspaceQuizzes])

  const activeQuiz = useMemo(
    () => (activeQuizId ? quizzes.find((q) => q.id === activeQuizId) ?? null : null),
    [quizzes, activeQuizId],
  )

  const filteredQuizzes = useMemo(() => {
    return quizzes.filter((q) => {
      const done = q.submitted || (q.attempts?.length ?? 0) > 0
      if (listFilter === "todo") return !done
      if (listFilter === "done") return done
      return true
    })
  }, [quizzes, listFilter])

  const todoCount = useMemo(
    () => quizzes.filter((q) => !q.submitted && (q.attempts?.length ?? 0) === 0).length,
    [quizzes],
  )
  const doneCount = quizzes.length - todoCount

  const persistUpdateQuiz = async (updated: Quiz) => {
    upsertQuiz(updated)
    if (!useBackendHistory) return
    try {
      await updateStudyArtifactApi(workspaceId, updated.id, {
        title: updated.title,
        data: buildQuizArtifactPayload(updated),
      })
    } catch {
      try {
        const res = await saveStudyArtifactApi(workspaceId, {
          document_id: updated.documentId,
          artifact_type: "quiz",
          title: updated.title,
          data: buildQuizArtifactPayload(updated),
        })
        const synced = mapArtifactToQuiz(res.artifact)
        if (synced) {
          deleteQuiz(updated.id)
          upsertQuiz(synced)
          onSelectQuizId(synced.id)
        }
      } catch {
        // Giữ trạng thái local
      }
    }
  }

  const handleSubmitQuiz = async (quiz: Quiz) => {
    if (quiz.submitted) return
    const total = quiz.questions.length
    const wrongQuestionIds = quiz.questions
      .filter((q) => quiz.answers[q.id] !== q.answerIndex)
      .map((q) => q.id)
    const score = total - wrongQuestionIds.length
    const percentage = total > 0 ? Math.round((score / total) * 100) : 0

    const attempt: QuizAttempt = {
      id: uid("att"),
      submittedAt: nowIso(),
      score,
      total,
      percentage,
      durationSeconds: elapsedSeconds,
      answers: { ...quiz.answers },
      wrongQuestionIds,
    }

    const updated: Quiz = {
      ...quiz,
      submitted: true,
      attempts: [attempt, ...(quiz.attempts ?? [])],
    }

    setInspectAttemptId(attempt.id)
    setReviewFilter("all")
    setSecondsLeft(null)
    await persistUpdateQuiz(updated)
    toast({
      title: `Hoàn thành: ${score}/${total} câu đúng (${percentage}%)`,
      tone: percentage >= 70 ? "success" : "info",
    })
  }

  const autoSubmitRef = useRef<() => void>(() => {})
  const autoSubmittedQuizIdRef = useRef<string | null>(null)
  useEffect(() => {
    autoSubmitRef.current = () => {
      if (activeQuiz && !activeQuiz.submitted) {
        toast({ title: "Hết thời gian làm bài — hệ thống tự động nộp bài", tone: "warning" })
        void handleSubmitQuiz(activeQuiz)
      }
    }
  })

  const resolvedQuizId = activeQuiz?.id ?? null
  const isActiveQuizSubmitted = Boolean(activeQuiz?.submitted)
  const isDrilling = Boolean(drillState)

  // Bộ đếm thời gian làm bài (chỉ phụ thuộc trạng thái kích hoạt ổn định, không reset mỗi lần click đáp án)
  useEffect(() => {
    if (!resolvedQuizId || isActiveQuizSubmitted || isDrilling) return
    const id = window.setInterval(() => {
      setElapsedSeconds((prev) => prev + 1)
      setSecondsLeft((prev) => (prev === null ? null : Math.max(0, prev - 1)))
    }, 1000)
    return () => window.clearInterval(id)
  }, [resolvedQuizId, isActiveQuizSubmitted, isDrilling])

  // Tách side-effect auto-submit ra khỏi state updater để không bị gọi 2 lần dưới React StrictMode
  useEffect(() => {
    if (secondsLeft !== 0) {
      autoSubmittedQuizIdRef.current = null
      return
    }
    if (!resolvedQuizId || isActiveQuizSubmitted || isDrilling) return
    if (autoSubmittedQuizIdRef.current === resolvedQuizId) return
    autoSubmittedQuizIdRef.current = resolvedQuizId
    autoSubmitRef.current()
  }, [secondsLeft, resolvedQuizId, isActiveQuizSubmitted, isDrilling])

  const runGenerateQuiz = async (customFocus?: string) => {
    const usedFocus = customFocus !== undefined ? customFocus : focusPrompt
    quizAbortRef.current?.abort()
    const controller = new AbortController()
    quizAbortRef.current = controller
    setIsGenerating(true)

    const activeDoc = selectedDocId
      ? documents.find((d) => d.id === selectedDocId) ?? null
      : null
    const ctx: StudySourceContext = {
      workspaceId,
      notebook: null,
      document: activeDoc,
      documentsInScope: activeDoc ? [activeDoc] : documents,
    }

    try {
      setStreamProgress({
        label: "Đang kết nối AI và trích xuất tài liệu...",
        completed: 0,
        total: questionCount,
      })
      const generated = await generateStudyQuizAsync(
        ctx,
        difficulty,
        questionCount,
        usedFocus,
        controller.signal,
        (prog) => {
          if (controller.signal.aborted) return
          setStreamProgress({
            label: prog.label,
            completed: prog.completed,
            total: prog.total || questionCount,
          })
        },
      )
      if (controller.signal.aborted) return

      const enriched: Quiz = {
        ...generated,
        timeLimitMinutes: timeLimitMinutes > 0 ? timeLimitMinutes : null,
      }

      let savedQuiz = enriched
      if (useBackendHistory) {
        try {
          const res = await saveStudyArtifactApi(workspaceId, {
            document_id: enriched.documentId,
            artifact_type: "quiz",
            title: enriched.title,
            data: buildQuizArtifactPayload(enriched),
          })
          const mapped = mapArtifactToQuiz(res.artifact)
          if (mapped) savedQuiz = mapped
        } catch {
          // Fallback local store
        }
      }

      upsertQuiz(savedQuiz)
      onSelectQuizId(savedQuiz.id)
      setDrillState(null)
      setInspectAttemptId(null)
      setReviewFilter("all")
      setCurrentIdx(0)
      setElapsedSeconds(0)
      setSecondsLeft(
        savedQuiz.timeLimitMinutes && savedQuiz.timeLimitMinutes > 0
          ? savedQuiz.timeLimitMinutes * 60
          : null,
      )

      toast({
        title: savedQuiz.isMock
          ? "Đã tạo bộ Quiz (Mô phỏng)"
          : "Đã tạo bộ Quiz bằng AI thành công",
        description: `${savedQuiz.questions.length} câu hỏi sẵn sàng làm bài.`,
        tone: savedQuiz.isMock ? "info" : "success",
      })
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return
      const msg = err instanceof Error && err.message ? err.message : "Vui lòng thử lại sau."
      toast({ title: "Không thể tạo Quiz", description: msg, tone: "error" })
    } finally {
      if (quizAbortRef.current === controller) {
        quizAbortRef.current = null
        setIsGenerating(false)
        setStreamProgress(null)
      }
    }
  }

  const handleOpenQuiz = (q: Quiz) => {
    setDrillState(null)
    setInspectAttemptId(q.attempts?.[0]?.id ?? null)
    setReviewFilter("all")
    setCurrentIdx(0)
    setElapsedSeconds(0)
    setShowAttemptHistory(false)
    setSecondsLeft(
      !q.submitted && q.timeLimitMinutes && q.timeLimitMinutes > 0
        ? q.timeLimitMinutes * 60
        : null,
    )
    onSelectQuizId(q.id)
  }

  const handleRetakeQuiz = async (q: Quiz) => {
    const resetQuiz: Quiz = {
      ...q,
      answers: {},
      submitted: false,
    }
    setDrillState(null)
    setInspectAttemptId(null)
    setReviewFilter("all")
    setCurrentIdx(0)
    setElapsedSeconds(0)
    setShowAttemptHistory(false)
    setSecondsLeft(
      q.timeLimitMinutes && q.timeLimitMinutes > 0 ? q.timeLimitMinutes * 60 : null,
    )
    onSelectQuizId(resetQuiz.id)
    await persistUpdateQuiz(resetQuiz)
  }

  const handleConfirmDeleteQuiz = async () => {
    if (!quizToDelete) return
    const target = quizToDelete
    try {
      if (useBackendHistory) {
        try {
          await deleteStudyArtifactApi(workspaceId, target.id)
        } catch {
          // Bỏ qua nếu bản ghi chưa lưu trên server
        }
      }
      deleteQuiz(target.id)
      if (activeQuizId === target.id) {
        onSelectQuizId(null)
        setDrillState(null)
      }
      setQuizToDelete(null)
      toast({ title: "Đã xóa bộ câu hỏi", tone: "info" })
    } catch {
      toast({ title: "Không thể xóa bộ câu hỏi", tone: "error" })
    }
  }

  if (activeQuiz && drillState && drillState.quizId === activeQuiz.id) {
    return (
      <QuizDrillView
        activeQuiz={activeQuiz}
        drillState={drillState}
        documents={documents}
        onUpdateDrillState={setDrillState}
        onExit={() => setDrillState(null)}
      />
    )
  }

  if (activeQuiz) {
    return (
      <QuizActiveView
        activeQuiz={activeQuiz}
        documents={documents}
        displayMode={displayMode}
        onDisplayModeChange={setDisplayMode}
        currentIdx={currentIdx}
        onCurrentIdxChange={setCurrentIdx}
        reviewFilter={reviewFilter}
        onReviewFilterChange={setReviewFilter}
        inspectAttemptId={inspectAttemptId}
        onInspectAttemptIdChange={setInspectAttemptId}
        showAttemptHistory={showAttemptHistory}
        onToggleAttemptHistory={() => setShowAttemptHistory((v) => !v)}
        secondsLeft={secondsLeft}
        elapsedSeconds={elapsedSeconds}
        isGenerating={isGenerating}
        onBackToList={() => {
          onSelectQuizId(null)
          setSecondsLeft(null)
        }}
        onSelectAnswer={(questionId, optIdx) =>
          upsertQuiz({
            ...activeQuiz,
            answers: { ...activeQuiz.answers, [questionId]: optIdx },
          })
        }
        onSubmitQuiz={() => void handleSubmitQuiz(activeQuiz)}
        onRetakeQuiz={() => void handleRetakeQuiz(activeQuiz)}
        onStartDrill={setDrillState}
        onGenerateWeakQuiz={(weakTopic) => {
          setFocusPrompt(weakTopic)
          void runGenerateQuiz(weakTopic)
        }}
      />
    )
  }

  return (
    <QuizListView
      documents={documents}
      selectedDocId={selectedDocId}
      onSelectDocId={onSelectDocId}
      focusPrompt={focusPrompt}
      onFocusPromptChange={setFocusPrompt}
      difficulty={difficulty}
      onDifficultyChange={setDifficulty}
      questionCount={questionCount}
      onQuestionCountChange={setQuestionCount}
      timeLimitMinutes={timeLimitMinutes}
      onTimeLimitMinutesChange={setTimeLimitMinutes}
      isGenerating={isGenerating}
      streamProgress={streamProgress}
      onCancelGenerate={() => {
        quizAbortRef.current?.abort()
        quizAbortRef.current = null
        setIsGenerating(false)
        setStreamProgress(null)
        toast({ title: "Đã hủy tạo Quiz AI", tone: "info" })
      }}
      onGenerate={() => void runGenerateQuiz()}
      quizzes={quizzes}
      filteredQuizzes={filteredQuizzes}
      listFilter={listFilter}
      onListFilterChange={setListFilter}
      todoCount={todoCount}
      doneCount={doneCount}
      onOpenQuiz={handleOpenQuiz}
      onRetakeQuiz={(q) => void handleRetakeQuiz(q)}
      quizToDelete={quizToDelete}
      onRequestDeleteQuiz={setQuizToDelete}
      onCancelDeleteQuiz={() => setQuizToDelete(null)}
      onConfirmDeleteQuiz={() => void handleConfirmDeleteQuiz()}
    />
  )
}
