import {
  ArrowLeft,
  ArrowRight,
  Check,
  Clock,
  History,
  ListChecks,
  RotateCcw,
  Sparkles,
  Target,
} from "lucide-react"
import { Badge, Button } from "@/components/ui"
import type { KnowledgeDocument, Quiz, QuizQuestion } from "@/types"
import { cn } from "@/utils/cn"
import { formatDateTime, relativeTime } from "@/utils/format"
import {
  DIFFICULTY_LABEL,
  buildWeakTopicsPrompt,
  formatDuration,
  type QuizDrillState,
} from "./quiz-utils"
import { QuizQuestionCard } from "./QuizQuestionCard"

export function QuizActiveView({
  activeQuiz,
  documents,
  displayMode,
  onDisplayModeChange,
  currentIdx,
  onCurrentIdxChange,
  reviewFilter,
  onReviewFilterChange,
  inspectAttemptId,
  onInspectAttemptIdChange,
  showAttemptHistory,
  onToggleAttemptHistory,
  secondsLeft,
  elapsedSeconds,
  isGenerating,
  onBackToList,
  onSelectAnswer,
  onSubmitQuiz,
  onRetakeQuiz,
  onStartDrill,
  onGenerateWeakQuiz,
}: {
  activeQuiz: Quiz
  documents: KnowledgeDocument[]
  displayMode: "single" | "all"
  onDisplayModeChange: (mode: "single" | "all") => void
  currentIdx: number
  onCurrentIdxChange: (idx: number) => void
  reviewFilter: "all" | "wrong"
  onReviewFilterChange: (filter: "all" | "wrong") => void
  inspectAttemptId: string | null
  onInspectAttemptIdChange: (id: string | null) => void
  showAttemptHistory: boolean
  onToggleAttemptHistory: () => void
  secondsLeft: number | null
  elapsedSeconds: number
  isGenerating: boolean
  onBackToList: () => void
  onSelectAnswer: (questionId: string, optionIndex: number) => void
  onSubmitQuiz: () => void
  onRetakeQuiz: () => void
  onStartDrill: (drill: QuizDrillState) => void
  onGenerateWeakQuiz: (weakTopic: string) => void
}) {
  const attempts = activeQuiz.attempts ?? []
  const inspectedAttempt =
    activeQuiz.submitted && inspectAttemptId
      ? attempts.find((a) => a.id === inspectAttemptId) ?? null
      : null
  const effectiveAnswers = inspectedAttempt ? inspectedAttempt.answers : activeQuiz.answers
  const wrongQuestions: QuizQuestion[] = activeQuiz.submitted
    ? activeQuiz.questions.filter((q) => effectiveAnswers[q.id] !== q.answerIndex)
    : []
  const correctCount = activeQuiz.questions.length - wrongQuestions.length
  const scorePct =
    activeQuiz.questions.length > 0
      ? Math.round((correctCount / activeQuiz.questions.length) * 100)
      : 0

  const visibleQuestions =
    activeQuiz.submitted && reviewFilter === "wrong"
      ? wrongQuestions
      : activeQuiz.questions

  const safeIdx =
    visibleQuestions.length > 0 ? Math.min(currentIdx, visibleQuestions.length - 1) : 0
  const singleQuestion = visibleQuestions[safeIdx] ?? null
  const answeredCount = Object.keys(activeQuiz.answers).length

  return (
    <div className="space-y-5">
      {/* Header thanh điều khiển bài làm */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between border-b border-[#DCE7E4] pb-4">
        <div className="space-y-1">
          <button
            type="button"
            onClick={onBackToList}
            className="inline-flex items-center gap-1 text-xs font-semibold text-[#087F73] hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Danh sách bộ đề</span>
          </button>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-bold text-[#172B29]">{activeQuiz.title}</h2>
            <Badge tone="neutral">{DIFFICULTY_LABEL[activeQuiz.difficulty]}</Badge>
            {activeQuiz.isMock ? <Badge tone="neutral">Mô phỏng</Badge> : null}
          </div>
          <p className="text-xs text-[#647C79]">
            {activeQuiz.questions.length} câu ·{" "}
            {activeQuiz.documentName || "Toàn bộ tài liệu workspace"} ·{" "}
            {attempts.length} lần làm
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!activeQuiz.submitted ? (
            <span
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold",
                secondsLeft !== null && secondsLeft <= 60
                  ? "border-amber-300 bg-amber-50 text-amber-800"
                  : "border-[#DCE7E4] bg-[#F1F6F5] text-[#172B29]",
              )}
            >
              <Clock className="h-3.5 w-3.5 text-[#087F73]" />
              {secondsLeft !== null
                ? `Còn ${formatDuration(secondsLeft)}`
                : formatDuration(elapsedSeconds)}
            </span>
          ) : null}

          <div className="inline-flex rounded-lg border border-[#DCE7E4] bg-[#F1F6F5] p-0.5 text-xs">
            <button
              type="button"
              onClick={() => onDisplayModeChange("single")}
              className={cn(
                "rounded-md px-2.5 py-1 font-medium transition-colors",
                displayMode === "single"
                  ? "bg-white text-[#087F73] shadow-2xs"
                  : "text-[#647C79] hover:text-[#172B29]",
              )}
            >
              Từng câu
            </button>
            <button
              type="button"
              onClick={() => onDisplayModeChange("all")}
              className={cn(
                "rounded-md px-2.5 py-1 font-medium transition-colors",
                displayMode === "all"
                  ? "bg-white text-[#087F73] shadow-2xs"
                  : "text-[#647C79] hover:text-[#172B29]",
              )}
            >
              Toàn bộ đề
            </button>
          </div>

          {activeQuiz.submitted ? (
            <Button
              variant="outline"
              size="sm"
              leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
              onClick={onRetakeQuiz}
            >
              Làm lại
            </Button>
          ) : null}
        </div>
      </div>

      {/* Banner kết quả & Ôn tập câu sai sau khi nộp bài */}
      {activeQuiz.submitted ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#DCE7E4] bg-[#F0FDFA] p-4 text-[#172B29]">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#087F73] text-white">
                <Check className="h-5 w-5" />
              </div>
              <div>
                <p className="text-sm font-bold text-[#087F73]">
                  Kết quả: {correctCount} / {activeQuiz.questions.length} câu đúng ({scorePct}%)
                </p>
                <p className="text-xs text-[#647C79]">
                  {inspectedAttempt
                    ? `Lần làm lúc ${formatDateTime(inspectedAttempt.submittedAt)}${
                        inspectedAttempt.durationSeconds
                          ? ` · Thời gian ${formatDuration(inspectedAttempt.durationSeconds)}`
                          : ""
                      }`
                    : null}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {attempts.length > 0 ? (
                <Button
                  variant="outline"
                  size="sm"
                  leftIcon={<History className="h-3.5 w-3.5" />}
                  onClick={onToggleAttemptHistory}
                >
                  Lịch sử ({attempts.length})
                </Button>
              ) : null}
              <Button
                size="sm"
                leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
                className="bg-[#087F73] text-white hover:bg-[#076b61]"
                onClick={onRetakeQuiz}
              >
                Làm lại bộ đề
              </Button>
            </div>
          </div>

          {showAttemptHistory && attempts.length > 0 ? (
            <div className="rounded-xl border border-[#DCE7E4] bg-white p-4 space-y-2.5">
              <h4 className="text-xs font-bold uppercase tracking-wider text-[#647C79]">
                Lịch sử các lần làm ({attempts.length})
              </h4>
              <div className="divide-y divide-[#DCE7E4]/70">
                {attempts.map((att, idx) => {
                  const isInspecting = (inspectedAttempt?.id ?? attempts[0]?.id) === att.id
                  return (
                    <div
                      key={att.id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-[#172B29]">
                          Lần {attempts.length - idx}
                        </span>
                        <Badge tone={att.percentage >= 70 ? "success" : "neutral"}>
                          {att.score}/{att.total} điểm ({att.percentage}%)
                        </Badge>
                        {att.durationSeconds != null ? (
                          <span className="text-[#647C79]">
                            · {formatDuration(att.durationSeconds)}
                          </span>
                        ) : null}
                        <span className="text-[#647C79]">
                          · {relativeTime(att.submittedAt)}
                        </span>
                      </div>
                      <Button
                        variant={isInspecting ? "outline" : "ghost"}
                        size="sm"
                        className="h-7 text-xs"
                        onClick={() => {
                          onInspectAttemptIdChange(att.id)
                          onReviewFilterChange("all")
                          onCurrentIdxChange(0)
                        }}
                      >
                        {isInspecting ? "Đang xem" : "Xem bài làm này"}
                      </Button>
                    </div>
                  )
                })}
              </div>
            </div>
          ) : null}

          {wrongQuestions.length > 0 ? (
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-amber-200 bg-amber-50/70 p-4">
              <div className="space-y-1">
                <div className="flex items-center gap-1.5 text-sm font-bold text-amber-950">
                  <Target className="h-4 w-4 text-amber-700" />
                  <span>Ôn tập {wrongQuestions.length} câu trả lời chưa đúng</span>
                </div>
                <p className="text-xs text-amber-900/80">
                  Luyện tập lại ngay những câu sai hoặc để AI tạo bộ Quiz mới tập trung vào các chủ đề còn yếu.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <Button
                  variant="outline"
                  size="sm"
                  leftIcon={<ListChecks className="h-3.5 w-3.5" />}
                  className="border-amber-300 bg-white text-amber-950 hover:bg-amber-100/70"
                  onClick={() =>
                    onStartDrill({
                      quizId: activeQuiz.id,
                      questions: wrongQuestions,
                      answers: {},
                      submitted: false,
                    })
                  }
                >
                  Luyện lại {wrongQuestions.length} câu sai
                </Button>
                <Button
                  size="sm"
                  loading={isGenerating}
                  leftIcon={<Sparkles className="h-3.5 w-3.5" />}
                  className="bg-[#087F73] text-white hover:bg-[#076b61]"
                  onClick={() => onGenerateWeakQuiz(buildWeakTopicsPrompt(wrongQuestions))}
                >
                  Tạo Quiz mới phần còn yếu
                </Button>
              </div>
            </div>
          ) : null}

          {wrongQuestions.length > 0 ? (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  onReviewFilterChange("all")
                  onCurrentIdxChange(0)
                }}
                className={cn(
                  "rounded-full px-3 py-1 text-xs font-medium border transition-colors",
                  reviewFilter === "all"
                    ? "border-[#087F73] bg-[#087F73] text-white"
                    : "border-[#DCE7E4] bg-white text-[#647C79] hover:text-[#172B29]",
                )}
              >
                Tất cả câu ({activeQuiz.questions.length})
              </button>
              <button
                type="button"
                onClick={() => {
                  onReviewFilterChange("wrong")
                  onCurrentIdxChange(0)
                }}
                className={cn(
                  "rounded-full px-3 py-1 text-xs font-medium border transition-colors",
                  reviewFilter === "wrong"
                    ? "border-rose-600 bg-rose-600 text-white"
                    : "border-[#DCE7E4] bg-white text-rose-700 hover:border-rose-400",
                )}
              >
                Chỉ câu sai ({wrongQuestions.length})
              </button>
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Thanh điều hướng số câu hỏi */}
      {visibleQuestions.length > 1 ? (
        <div className="flex flex-wrap items-center gap-1.5">
          {visibleQuestions.map((q, idx) => {
            const sel = effectiveAnswers[q.id]
            const isAnswered = sel !== undefined
            const isRight = sel === q.answerIndex
            const isCurrent = displayMode === "single" && idx === safeIdx

            let pillStyle = "border-[#DCE7E4] bg-white text-[#647C79]"
            if (activeQuiz.submitted) {
              pillStyle = isRight
                ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                : "border-rose-300 bg-rose-50 text-rose-800"
            } else if (isAnswered) {
              pillStyle = "border-[#087F73]/40 bg-[#E6F3F1] text-[#087F73]"
            }

            return (
              <button
                key={`nav-${q.id}`}
                type="button"
                onClick={() => {
                  onCurrentIdxChange(idx)
                  if (displayMode === "all") {
                    document
                      .getElementById(`quiz-q-${q.id}`)
                      ?.scrollIntoView({ behavior: "smooth", block: "nearest" })
                  }
                }}
                className={cn(
                  "h-7 min-w-7 rounded-lg border px-2 text-xs font-semibold transition-all",
                  pillStyle,
                  isCurrent ? "ring-2 ring-[#087F73] ring-offset-1" : "",
                )}
              >
                {idx + 1}
              </button>
            )
          })}
        </div>
      ) : null}

      {/* Hiển thị câu hỏi (Từng câu hoặc Toàn bộ đề) */}
      {displayMode === "single" && singleQuestion ? (
        <div className="space-y-4">
          <QuizQuestionCard
            question={singleQuestion}
            index={safeIdx}
            selectedOption={effectiveAnswers[singleQuestion.id]}
            submitted={activeQuiz.submitted}
            documents={documents}
            onSelect={(optIdx) => onSelectAnswer(singleQuestion.id, optIdx)}
          />

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#DCE7E4] pt-4">
            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={safeIdx === 0}
                leftIcon={<ArrowLeft className="h-3.5 w-3.5" />}
                onClick={() => onCurrentIdxChange(Math.max(0, safeIdx - 1))}
              >
                Câu trước
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={safeIdx >= visibleQuestions.length - 1}
                onClick={() =>
                  onCurrentIdxChange(Math.min(visibleQuestions.length - 1, safeIdx + 1))
                }
              >
                <span>Câu tiếp</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </div>

            <div className="flex items-center gap-3">
              <span className="text-xs text-[#647C79]">
                {activeQuiz.submitted
                  ? `Câu ${safeIdx + 1} / ${visibleQuestions.length}`
                  : `Đã chọn ${answeredCount} / ${activeQuiz.questions.length} câu`}
              </span>
              {!activeQuiz.submitted ? (
                <Button
                  className="bg-[#087F73] text-white hover:bg-[#076b61]"
                  onClick={onSubmitQuiz}
                >
                  Nộp bài
                </Button>
              ) : null}
            </div>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {visibleQuestions.map((q, idx) => (
            <QuizQuestionCard
              key={q.id}
              question={q}
              index={idx}
              selectedOption={effectiveAnswers[q.id]}
              submitted={activeQuiz.submitted}
              documents={documents}
              onSelect={(optIdx) => onSelectAnswer(q.id, optIdx)}
            />
          ))}

          {!activeQuiz.submitted ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#DCE7E4] pt-4">
              <Button
                className="bg-[#087F73] text-white hover:bg-[#076b61]"
                onClick={onSubmitQuiz}
              >
                Nộp bài
              </Button>
              <span className="text-xs text-[#647C79]">
                Đã trả lời {answeredCount} / {activeQuiz.questions.length} câu
              </span>
            </div>
          ) : null}
        </div>
      )}
    </div>
  )
}
