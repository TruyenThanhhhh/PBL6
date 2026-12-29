import { Filter, Pencil, Plus, Search, Trash2 } from "lucide-react"
import { Badge, Button, Input } from "@/components/ui"
import type { Flashcard } from "@/types"

export function FlashcardManageList({
  totalCards,
  managedCards,
  cardSearch,
  onCardSearchChange,
  onDeduplicate,
  onAddCard,
  onEditCard,
  onDeleteCard,
}: {
  totalCards: number
  managedCards: Flashcard[]
  cardSearch: string
  onCardSearchChange: (value: string) => void
  onDeduplicate: () => void
  onAddCard: () => void
  onEditCard: (card: Flashcard) => void
  onDeleteCard: (card: Flashcard) => void
}) {
  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#786F68]" />
          <Input
            value={cardSearch}
            onChange={(e) => onCardSearchChange(e.target.value)}
            placeholder="Tìm kiếm theo mặt trước, mặt sau hoặc ví dụ..."
            className="h-9 pl-8 text-xs bg-white"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            leftIcon={<Filter className="h-3.5 w-3.5" />}
            onClick={onDeduplicate}
          >
            Lọc thẻ trùng lặp
          </Button>
          <Button
            size="sm"
            leftIcon={<Plus className="h-3.5 w-3.5" />}
            onClick={onAddCard}
            className="bg-[#C8754B] hover:bg-[#B4623B] text-white"
          >
            + Thêm thẻ
          </Button>
        </div>
      </div>

      {managedCards.length === 0 ? (
        <p className="rounded-2xl border border-dashed border-[#EAE2D9] bg-[#F5F0EA] px-4 py-8 text-center text-xs text-[#786F68]">
          {totalCards === 0
            ? "Bộ thẻ này chưa có thẻ nào. Hãy bấm + Thêm thẻ để tạo."
            : "Không tìm thấy thẻ nào khớp với từ khóa tìm kiếm."}
        </p>
      ) : (
        <div className="space-y-2.5">
          {managedCards.map((card, idx) => (
            <div
              key={card.id}
              className="rounded-xl border border-[#EAE2D9] bg-white p-4 transition-colors hover:border-[#C8754B]/40 space-y-2"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex h-5 min-w-5 items-center justify-center rounded-md bg-[#F5F0EA] px-1.5 text-[11px] font-bold text-[#231F1D]">
                    #{idx + 1}
                  </span>
                  <Badge
                    tone={
                      card.status === "remembered"
                        ? "success"
                        : card.status === "review"
                          ? "warning"
                          : "neutral"
                    }
                  >
                    {card.status === "remembered"
                      ? "Đã nhớ"
                      : card.status === "review"
                        ? "Cần ôn"
                        : "Thẻ mới"}
                  </Badge>
                  {card.citation?.documentName ? (
                    <span className="text-[11px] text-[#786F68]">
                      {card.citation.documentName} · Trang {card.citation.pageNumber ?? 1}
                    </span>
                  ) : null}
                </div>

                <div className="flex items-center gap-1">
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-7 px-2 text-xs text-[#786F68] hover:text-[#C8754B]"
                    leftIcon={<Pencil className="h-3 w-3" />}
                    onClick={() => onEditCard(card)}
                  >
                    Sửa
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 text-[#786F68] hover:text-red-600"
                    onClick={() => onDeleteCard(card)}
                    aria-label="Xóa thẻ"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 pt-1">
                <div className="rounded-lg bg-[#F5F0EA] px-3 py-2 border border-[#EAE2D9]/60">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-[#786F68]">
                    Mặt trước
                  </div>
                  <p className="mt-0.5 text-sm font-semibold text-[#231F1D] break-words">
                    {card.front}
                  </p>
                </div>
                <div className="rounded-lg bg-[#F5F0EA] px-3 py-2 border border-[#EAE2D9]/60">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-[#C8754B]">
                    Mặt sau
                  </div>
                  <p className="mt-0.5 text-sm text-[#231F1D] break-words">{card.back}</p>
                  {card.example ? (
                    <p className="mt-1 text-[11px] italic text-[#786F68]">
                      Ví dụ: {card.example}
                    </p>
                  ) : null}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
