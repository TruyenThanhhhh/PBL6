import type { StudyArtifactRecord } from "@/services/api"
import type { Flashcard, FlashcardDeck, FlashcardStyle } from "@/types"
import { nowIso } from "@/utils/format"

export interface CardFormValues {
  front: string
  back: string
  example: string
  documentId: string | null
  pageNumber: number
}

export const CARD_STYLE_META: Record<
  FlashcardStyle,
  { label: string; frontHeader: string; backHeader: string; hint: string }
> = {
  term_definition: {
    label: "Thuật ngữ – Định nghĩa",
    frontHeader: "Mặt trước · Thuật ngữ / Khái niệm",
    backHeader: "Mặt sau · Định nghĩa & Luận giải",
    hint: "Nhấn để xem định nghĩa",
  },
  vocabulary: {
    label: "Từ vựng – Nghĩa",
    frontHeader: "Mặt trước · Từ vựng",
    backHeader: "Mặt sau · Nghĩa tiếng Việt & Cách dùng",
    hint: "Nhấn để xem nghĩa",
  },
  qa: {
    label: "Câu hỏi – Trả lời",
    frontHeader: "Mặt trước · Câu hỏi",
    backHeader: "Mặt sau · Đáp án & Giải thích",
    hint: "Nhấn để xem đáp án",
  },
  cloze: {
    label: "Điền khuyết – Ghi nhớ",
    frontHeader: "Mặt trước · Điền vào chỗ trống",
    backHeader: "Mặt sau · Từ khóa & Ngữ cảnh",
    hint: "Nhấn để kiểm tra đáp án",
  },
}

const SRS_INTERVALS_DAYS = [1, 3, 7, 14, 30]

export function computeNextIntervalDays(currentDays: number): number {
  for (const d of SRS_INTERVALS_DAYS) {
    if (d > currentDays) return d
  }
  return 30
}

export function isCardDue(card: Flashcard, nowMs: number): boolean {
  if (card.status === "review" || card.status === "new") return true
  if (!card.nextReviewAt) return false
  const dueMs = Date.parse(card.nextReviewAt)
  return !Number.isNaN(dueMs) && dueMs <= nowMs
}

function smartCardPriority(card: Flashcard, nowMs: number): number {
  if (card.status === "review") return 0
  if (card.status === "remembered" && isCardDue(card, nowMs)) return 1
  if (card.status === "new") return 2
  return 3
}

export function sortCardsSmart(cards: Flashcard[], nowMs: number): Flashcard[] {
  return [...cards].sort((a, b) => {
    const rankDiff = smartCardPriority(a, nowMs) - smartCardPriority(b, nowMs)
    if (rankDiff !== 0) return rankDiff
    const aDue = a.nextReviewAt ? Date.parse(a.nextReviewAt) : 0
    const bDue = b.nextReviewAt ? Date.parse(b.nextReviewAt) : 0
    return aDue - bDue
  })
}

export function formatSrsBadge(card: Flashcard, nowMs: number): string {
  if (card.status === "review") return "Ưu tiên ôn lại"
  if (card.status === "new") return "Thẻ mới"
  if (card.nextReviewAt) {
    const dueMs = Date.parse(card.nextReviewAt)
    if (!Number.isNaN(dueMs)) {
      if (dueMs <= nowMs) return "Đến hạn ôn SRS"
      const daysLeft = Math.max(1, Math.ceil((dueMs - nowMs) / 86_400_000))
      return `Ôn lại sau ${daysLeft} ngày`
    }
  }
  return card.intervalDays ? `Chu kỳ ${card.intervalDays} ngày` : "Đã nhớ"
}

export function mapArtifactToDeck(record: StudyArtifactRecord): FlashcardDeck | null {
  if (record.artifact_type !== "flashcard_deck") return null
  const data = (record.data ?? {}) as Record<string, unknown>
  const rawCards = Array.isArray(data.cards) ? (data.cards as Flashcard[]) : []
  const rawStyle = String(data.cardStyle ?? "term_definition")
  const cardStyle: FlashcardStyle =
    rawStyle === "qa" || rawStyle === "vocabulary" || rawStyle === "cloze"
      ? rawStyle
      : "term_definition"

  return {
    id: record.id,
    workspaceId: record.workspace_id,
    documentId: record.document_id ?? null,
    documentName: typeof data.documentName === "string" ? data.documentName : null,
    title: record.title || "Bộ thẻ Flashcards",
    cardStyle,
    focusPrompt: typeof data.focusPrompt === "string" ? data.focusPrompt : undefined,
    cards: rawCards.map((c, idx) => ({
      ...c,
      id: c.id || `${record.id}-c-${idx + 1}`,
      workspaceId: record.workspace_id,
      deckId: record.id,
      status: c.status === "remembered" || c.status === "review" ? c.status : "new",
    })),
    createdAt: record.created_at || nowIso(),
    updatedAt:
      typeof data.updatedAt === "string"
        ? data.updatedAt
        : record.created_at || nowIso(),
    lastStudiedAt: typeof data.lastStudiedAt === "string" ? data.lastStudiedAt : null,
    isMock: Boolean(data.isMock),
  }
}

export function buildDeckArtifactPayload(deck: FlashcardDeck) {
  return {
    documentName: deck.documentName ?? null,
    cardStyle: deck.cardStyle,
    focusPrompt: deck.focusPrompt ?? "",
    cards: deck.cards,
    updatedAt: deck.updatedAt,
    lastStudiedAt: deck.lastStudiedAt ?? null,
    isMock: Boolean(deck.isMock),
  }
}
