import {
  ArrowRight,
  ClipboardList,
  RotateCcw,
  Sparkles,
  Trash2,
  X,
} from "lucide-react"
import { ConfirmDialog } from "@/components/common/NameDialog"
import { Badge, Button, Input, Select } from "@/components/ui"
import type { KnowledgeDocument, Quiz } from "@/types"
import { cn } from "@/utils/cn"
import { relativeTime } from "@/utils/format"
import { DIFFICULTY_LABEL } from "./quiz-utils"

export function QuizListView({
  documents,
  selectedDocId,
  onSelectDocId,
  focusPrompt,
  onFocusPromptChange,
  difficulty,
  onDifficultyChange,
  questionCount,
  onQuestionCountChange,
  timeLimitMinutes,
  onTimeLimitMinutesChange,
  isGenerating,
  streamProgress,
  onCancelGenerate,
  onGenerate,
  quizzes,
  filteredQuizzes,
  listFilter,
  onListFilterChange,
  todoCount,
  doneCount,
  onOpenQuiz,
  onRetakeQuiz,
  quizToDelete,
  onRequestDeleteQuiz,
  onCancelDeleteQuiz,
  onConfirmDeleteQuiz,
}: {
  documents: KnowledgeDocument[]
  selectedDocId: string
  onSelectDocId: (docId: string) => void
  focusPrompt: string
  onFocusPromptChange: (value: string) => void
  difficulty: "easy" | "medium" | "hard"
  onDifficultyChange: (value: "easy" | "medium" | "hard") => void
  questionCount: number
  onQuestionCountChange: (value: number) => void
  timeLimitMinutes: number
  onTimeLimitMinutesChange: (value: number) => void
  isGenerating: boolean
  streamProgress?: { label: string; completed: number; total: number } | null
  onCancelGenerate: () => void
  onGenerate: () => void
  quizzes: Quiz[]
  filteredQuizzes: Quiz[]
  listFilter: "all" | "todo" | "done"
  onListFilterChange: (value: "all" | "todo" | "done") => void
  todoCount: number
  doneCount: number
  onOpenQuiz: (quiz: Quiz) => void
  onRetakeQuiz: (quiz: Quiz) => void
  quizToDelete: Quiz | null
  onRequestDeleteQuiz: (quiz: Quiz) => void
  onCancelDeleteQuiz: () => void
  onConfirmDeleteQuiz: () => void
}) {
  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold text-[#172B29]">Trắc nghiệm AI</h2>
          <p className="mt-0.5 text-xs text-[#647C79]">
            Tạo bài kiểm tra từ tài liệu của bạn với đáp án, giải thích và trích dẫn nguồn gốc.
          </p>
        </div>
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#F1F6F5] text-[#087F73]">
          <ClipboardList className="h-4.5 w-4.5" />
        </div>
      </div>

      {/* Form tạo bộ câu hỏi mới */}
      <div className="rounded-2xl border border-[#DCE7E4] bg-[#FBFDFC] p-5 space-y-4">
        <h3 className="text-sm font-bold text-[#172B29]">Tạo bộ câu hỏi mới</h3>

        <div className="space-y-1.5">
          <label
            htmlFor="quiz-focus-input"
            className="block text-xs font-medium text-[#647C79]"
          >
            Chủ đề (không bắt buộc)
          </label>
          <Input
            id="quiz-focus-input"
            value={focusPrompt}
            disabled={isGenerating}
            onChange={(e) => onFocusPromptChange(e.target.value)}
            placeholder="VD: Ngữ pháp JLPT N3, chương 2..."
            className="bg-white"
          />
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="space-y-1.5">
            <label
              htmlFor="quiz-doc-select"
              className="block text-xs font-medium text-[#647C79]"
            >
              Tài liệu nguồn
            </label>
            <Select
              id="quiz-doc-select"
              disabled={isGenerating}
              value={selectedDocId}
              onChange={(e) => onSelectDocId(e.target.value)}
              className="bg-white text-xs"
            >
              <option value="">Tất cả tài liệu ({documents.length})</option>
              {documents.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.fileName}
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="quiz-difficulty-select"
              className="block text-xs font-medium text-[#647C79]"
            >
              Độ khó
            </label>
            <Select
              id="quiz-difficulty-select"
              disabled={isGenerating}
              value={difficulty}
              onChange={(e) =>
                onDifficultyChange(e.target.value as "easy" | "medium" | "hard")
              }
              className="bg-white text-xs"
            >
              <option value="easy">Dễ</option>
              <option value="medium">Vừa</option>
              <option value="hard">Khó</option>
            </Select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="quiz-count-select"
              className="block text-xs font-medium text-[#647C79]"
            >
              Số câu hỏi
            </label>
            <Select
              id="quiz-count-select"
              disabled={isGenerating}
              value={String(questionCount)}
              onChange={(e) => onQuestionCountChange(Number(e.target.value))}
              className="bg-white text-xs"
            >
              <option value="3">3 câu</option>
              <option value="5">5 câu</option>
              <option value="10">10 câu</option>
              <option value="15">15 câu</option>
              <option value="20">20 câu</option>
            </Select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="quiz-timer-select"
              className="block text-xs font-medium text-[#647C79]"
            >
              Giới hạn thời gian
            </label>
            <Select
              id="quiz-timer-select"
              disabled={isGenerating}
              value={String(timeLimitMinutes)}
              onChange={(e) => onTimeLimitMinutesChange(Number(e.target.value))}
              className="bg-white text-xs"
            >
              <option value="0">Không giới hạn</option>
              <option value="5">5 phút</option>
              <option value="10">10 phút</option>
              <option value="15">15 phút</option>
              <option value="30">30 phút</option>
            </Select>
          </div>
        </div>

        {isGenerating && streamProgress ? (
          <div className="rounded-xl border border-[#DCE7E4] bg-white px-3.5 py-2.5 space-y-1.5">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="font-medium text-[#172B29]">{streamProgress.label}</span>
              <span className="font-semibold text-[#087F73]">
                {streamProgress.completed}/{streamProgress.total} câu
              </span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#E8F3F1]">
              <div
                className="h-full rounded-full bg-[#087F73] transition-all duration-300"
                style={{
                  width: `${Math.max(
                    8,
                    Math.min(
                      100,
                      Math.round(
                        (streamProgress.completed / Math.max(1, streamProgress.total)) * 100,
                      ),
                    ),
                  )}%`,
                }}
              />
            </div>
          </div>
        ) : null}

        <div className="flex items-center justify-end gap-2 pt-1">
          {isGenerating ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              leftIcon={<X className="h-3.5 w-3.5" />}
              onClick={onCancelGenerate}
            >
              Hủy
            </Button>
          ) : null}
          <Button
            size="sm"
            leftIcon={<Sparkles className="h-3.5 w-3.5" />}
            loading={isGenerating}
            onClick={onGenerate}
            className="bg-[#087F73] hover:bg-[#076b61] text-white"
          >
            {isGenerating ? "Đang tạo Quiz..." : "Tạo Quiz AI"}
          </Button>
        </div>
      </div>

      {/* Danh sách bộ đề đã tạo */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-[#172B29]">
            Bộ đề của tôi ({quizzes.length})
          </h3>

          <div className="inline-flex rounded-full border border-[#DCE7E4] bg-white p-0.5 text-xs">
            <button
              type="button"
              onClick={() => onListFilterChange("all")}
              className={cn(
                "rounded-full px-3 py-1 font-medium transition-colors",
                listFilter === "all"
                  ? "bg-[#172B29] text-white"
                  : "text-[#647C79] hover:text-[#172B29]",
              )}
            >
              Tất cả ({quizzes.length})
            </button>
            <button
              type="button"
              onClick={() => onListFilterChange("todo")}
              className={cn(
                "rounded-full px-3 py-1 font-medium transition-colors",
                listFilter === "todo"
                  ? "bg-[#172B29] text-white"
                  : "text-[#647C79] hover:text-[#172B29]",
              )}
            >
              Chưa làm ({todoCount})
            </button>
            <button
              type="button"
              onClick={() => onListFilterChange("done")}
              className={cn(
                "rounded-full px-3 py-1 font-medium transition-colors",
                listFilter === "done"
                  ? "bg-[#172B29] text-white"
                  : "text-[#647C79] hover:text-[#172B29]",
              )}
            >
              Đã làm ({doneCount})
            </button>
          </div>
        </div>

        {quizzes.length === 0 ? (
          <p className="rounded-xl border border-dashed border-[#DCE7E4] bg-[#F9FCFB] px-4 py-5 text-center text-xs text-[#647C79]">
            Chưa có bộ đề nào trong workspace này. Hãy thiết lập ở khung phía trên và bấm{" "}
            <strong className="text-[#172B29]">Tạo Quiz AI</strong> để bắt đầu.
          </p>
        ) : filteredQuizzes.length === 0 ? (
          <p className="rounded-xl border border-dashed border-[#DCE7E4] bg-[#F9FCFB] px-4 py-5 text-center text-xs text-[#647C79]">
            Không có bộ đề nào ở trạng thái này.
          </p>
        ) : (
          <div className="space-y-3">
            {filteredQuizzes.map((q) => {
              const attempts = q.attempts ?? []
              const latestAttempt = attempts[0] ?? null
              const correctFallback = q.questions.filter(
                (item) => q.answers[item.id] === item.answerIndex,
              ).length
              const hasScore = q.submitted || latestAttempt !== null
              const displayScore = latestAttempt ? latestAttempt.score : correctFallback
              const displayTotal = latestAttempt ? latestAttempt.total : q.questions.length

              return (
                <div
                  key={q.id}
                  className="rounded-2xl border border-[#DCE7E4] bg-white p-4 transition-all hover:border-[#087F73]/40 hover:shadow-xs space-y-3"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 space-y-1">
                      <h4 className="text-sm font-bold text-[#172B29]">{q.title}</h4>
                      <p className="text-xs text-[#647C79]">
                        {q.questions.length} câu · Độ khó {DIFFICULTY_LABEL[q.difficulty].toLowerCase()}{" "}
                        · {q.documentName || "Toàn bộ workspace"}
                        {q.timeLimitMinutes ? ` · ${q.timeLimitMinutes} phút` : ""}
                        {attempts.length > 0 ? ` · ${attempts.length} lần làm` : ""}
                      </p>
                    </div>

                    <div className="flex flex-col items-end gap-1 shrink-0">
                      <Badge tone={hasScore ? "success" : "neutral"}>
                        {hasScore ? "Đã làm" : "Chưa làm"}
                      </Badge>
                      {hasScore ? (
                        <span className="text-xs font-bold text-[#087F73]">
                          {displayScore}/{displayTotal} điểm
                        </span>
                      ) : null}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                    <span className="text-[11px] text-[#647C79]">
                      {q.createdAt ? `Tạo ${relativeTime(q.createdAt)}` : "Bộ đề có sẵn"}
                    </span>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-[#647C79] hover:text-red-600"
                        onClick={() => onRequestDeleteQuiz(q)}
                        aria-label={`Xóa bộ đề ${q.title}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>

                      {hasScore ? (
                        <>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => onOpenQuiz(q)}
                          >
                            Xem kết quả
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
                            onClick={() => onRetakeQuiz(q)}
                          >
                            Làm lại
                          </Button>
                        </>
                      ) : (
                        <Button
                          size="sm"
                          onClick={() => onOpenQuiz(q)}
                          className="bg-[#087F73] text-white hover:bg-[#076b61]"
                        >
                          <span>Làm bài</span>
                          <ArrowRight className="h-3.5 w-3.5" />
                        </Button>
                      )}
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>

      <ConfirmDialog
        open={Boolean(quizToDelete)}
        title="Xóa bộ câu hỏi?"
        description={`Bạn có chắc muốn xóa "${quizToDelete?.title ?? ""}" cùng lịch sử làm bài?`}
        onClose={onCancelDeleteQuiz}
        onConfirm={onConfirmDeleteQuiz}
      />
    </div>
  )
}
