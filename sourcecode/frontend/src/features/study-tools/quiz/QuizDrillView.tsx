import { ArrowLeft, RotateCcw, Target } from "lucide-react"
import { Button } from "@/components/ui"
import type { KnowledgeDocument, Quiz } from "@/types"
import type { QuizDrillState } from "./quiz-utils"
import { QuizQuestionCard } from "./QuizQuestionCard"

export function QuizDrillView({
  activeQuiz,
  drillState,
  documents,
  onUpdateDrillState,
  onExit,
}: {
  activeQuiz: Quiz
  drillState: QuizDrillState
  documents: KnowledgeDocument[]
  onUpdateDrillState: (next: QuizDrillState) => void
  onExit: () => void
}) {
  const drillScore = drillState.questions.filter(
    (q) => drillState.answers[q.id] === q.answerIndex,
  ).length
  const answeredCount = Object.keys(drillState.answers).length

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#DCE7E4] pb-4">
        <div className="space-y-1">
          <button
            type="button"
            onClick={onExit}
            className="inline-flex items-center gap-1 text-xs font-semibold text-[#087F73] hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Quay lại kết quả đầy đủ</span>
          </button>
          <h2 className="text-lg font-bold text-[#172B29]">
            Ôn tập câu sai · {activeQuiz.title}
          </h2>
          <p className="text-xs text-[#647C79]">
            Luyện tập lại {drillState.questions.length} câu hỏi bạn đã trả lời chưa đúng ở lần trước.
          </p>
        </div>

        <Button
          variant="outline"
          size="sm"
          leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
          onClick={() =>
            onUpdateDrillState({ ...drillState, answers: {}, submitted: false })
          }
        >
          Làm lại lượt ôn
        </Button>
      </div>

      {drillState.submitted ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-[#F0FDFA] p-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#087F73] text-white">
              <Target className="h-5 w-5" />
            </div>
            <div>
              <p className="text-sm font-bold text-[#087F73]">
                Kết quả ôn tập: {drillScore} / {drillState.questions.length} câu đúng
              </p>
              <p className="text-xs text-[#647C79]">
                {drillScore === drillState.questions.length
                  ? "Tuyệt vời! Bạn đã khắc phục toàn bộ các câu sai trước đó."
                  : "Tiếp tục xem giải thích và tài liệu gốc để ghi nhớ sâu hơn."}
              </p>
            </div>
          </div>
          <Button
            size="sm"
            className="bg-[#087F73] text-white hover:bg-[#076b61]"
            onClick={onExit}
          >
            Xong, quay lại kết quả
          </Button>
        </div>
      ) : null}

      <div className="space-y-4">
        {drillState.questions.map((q, idx) => (
          <QuizQuestionCard
            key={q.id}
            question={q}
            index={idx}
            selectedOption={drillState.answers[q.id]}
            submitted={drillState.submitted}
            documents={documents}
            onSelect={(optIdx) =>
              onUpdateDrillState({
                ...drillState,
                answers: { ...drillState.answers, [q.id]: optIdx },
              })
            }
          />
        ))}
      </div>

      <div className="flex items-center justify-between border-t border-[#DCE7E4] pt-4">
        <Button
          disabled={drillState.submitted}
          className="bg-[#087F73] text-white hover:bg-[#076b61]"
          onClick={() => onUpdateDrillState({ ...drillState, submitted: true })}
        >
          Kiểm tra đáp án
        </Button>
        <span className="text-xs text-[#647C79]">
          Đã chọn {answeredCount} / {drillState.questions.length} câu
        </span>
      </div>
    </div>
  )
}
