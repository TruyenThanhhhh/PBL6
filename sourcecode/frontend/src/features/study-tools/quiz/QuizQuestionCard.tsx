import { Link } from "react-router-dom"
import { BookOpen, CheckCircle2, ExternalLink, XCircle } from "lucide-react"
import { Badge } from "@/components/ui"
import type { KnowledgeDocument, QuizQuestion } from "@/types"
import { cn } from "@/utils/cn"
import { LETTERS } from "./quiz-utils"

export function QuizQuestionCard({
  question,
  index,
  selectedOption,
  submitted,
  documents,
  onSelect,
}: {
  question: QuizQuestion
  index: number
  selectedOption: number | undefined
  submitted: boolean
  documents: KnowledgeDocument[]
  onSelect: (optionIndex: number) => void
}) {
  const isCorrect = selectedOption === question.answerIndex
  const matchedDoc = question.citation?.documentId
    ? documents.find((d) => d.id === question.citation?.documentId)
    : undefined

  const sourceHref = (() => {
    if (!question.citation?.documentId || !matchedDoc || matchedDoc.mock) return null
    const params = new URLSearchParams()
    if (question.citation.pageNumber != null) {
      params.set("page", String(question.citation.pageNumber))
    }
    if (question.citation.chunkIndex != null) {
      params.set("chunk", String(question.citation.chunkIndex))
    }
    const qs = params.toString()
    return `/documents/${question.citation.documentId}${qs ? `?${qs}` : ""}`
  })()

  return (
    <div
      id={`quiz-q-${question.id}`}
      className="rounded-xl border border-[#EAE2D9] bg-white p-5 space-y-3"
    >
      <div className="flex items-start gap-2.5">
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-[#F5F0EA] text-xs font-bold text-[#C8754B]">
          {index + 1}
        </span>
        <p className="text-sm font-bold text-[#231F1D] leading-snug">{question.prompt}</p>
      </div>

      <div className="space-y-2 pt-1">
        {question.options.map((opt, optIdx) => {
          const isChosen = selectedOption === optIdx
          const isRightAnswer = question.answerIndex === optIdx

          let optionStyle = "border-[#EAE2D9] bg-white text-[#231F1D] hover:bg-[#F5F0EA]"
          if (submitted) {
            if (isRightAnswer) {
              optionStyle = "border-emerald-500 bg-emerald-50/70 text-emerald-950 font-semibold"
            } else if (isChosen && !isRightAnswer) {
              optionStyle = "border-rose-400 bg-rose-50/70 text-rose-950 line-through"
            } else {
              optionStyle = "border-[#EAE2D9] opacity-60"
            }
          } else if (isChosen) {
            optionStyle = "border-[#C8754B] bg-[#F9EBE2] font-semibold text-[#C8754B]"
          }

          return (
            <button
              key={`${question.id}-opt-${optIdx}`}
              type="button"
              disabled={submitted}
              onClick={() => onSelect(optIdx)}
              className={cn(
                "flex w-full items-center gap-3 rounded-xl border p-3 text-left text-xs sm:text-[13px] transition-all",
                optionStyle,
              )}
            >
              <span
                className={cn(
                  "flex h-6 w-6 shrink-0 items-center justify-center rounded-lg text-xs font-bold",
                  isChosen ? "bg-[#C8754B] text-white" : "bg-[#F5F0EA] text-[#786F68]",
                )}
              >
                {LETTERS[optIdx] ?? optIdx + 1}
              </span>
              <span className="flex-1">{opt}</span>
              {submitted && isRightAnswer ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              ) : null}
              {submitted && isChosen && !isRightAnswer ? (
                <XCircle className="h-4 w-4 shrink-0 text-rose-500" />
              ) : null}
            </button>
          )
        })}
      </div>

      {submitted ? (
        <div className="space-y-2 pt-1">
          <div
            className={cn(
              "rounded-xl p-3 text-xs leading-relaxed border",
              isCorrect
                ? "bg-emerald-50 text-emerald-900 border-emerald-200"
                : "bg-rose-50 text-rose-900 border-rose-200",
            )}
          >
            <p>
              <strong>
                {isCorrect
                  ? "✓ Chính xác:"
                  : `✕ Chưa chính xác (Đáp án đúng: ${LETTERS[question.answerIndex] ?? question.answerIndex + 1}):`}
              </strong>{" "}
              {question.explanation}
            </p>
          </div>

          {question.citation ? (
            <div className="rounded-xl border border-[#EAE2D9] bg-[#F5F0EA] p-3 text-xs space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-semibold text-[#231F1D]">
                  <BookOpen className="h-3.5 w-3.5 text-[#C8754B]" />
                  <span>Nguồn đối chiếu: {question.citation.documentName}</span>
                  {question.citation.pageNumber != null ? (
                    <Badge tone="neutral">Trang {question.citation.pageNumber}</Badge>
                  ) : null}
                </span>

                {sourceHref ? (
                  <Link
                    to={sourceHref}
                    className="inline-flex items-center gap-1 font-semibold text-[#C8754B] hover:underline"
                  >
                    <span>Mở tài liệu gốc</span>
                    <ExternalLink className="h-3 w-3" />
                  </Link>
                ) : null}
              </div>

              {question.citation.snippet ? (
                <p className="line-clamp-2 italic text-[11.5px] leading-relaxed text-[#786F68]">
                  &ldquo;{question.citation.snippet}&rdquo;
                </p>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
