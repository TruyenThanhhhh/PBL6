import { useState } from "react"
import { Button, Input, Select, Textarea } from "@/components/ui"
import type { Flashcard, KnowledgeDocument } from "@/types"
import type { CardFormValues } from "./flashcards-utils"

export function FlashcardEditorForm({
  initialCard,
  documents,
  defaultDocId,
  onClose,
  onSave,
}: {
  initialCard: Flashcard | null
  documents: KnowledgeDocument[]
  defaultDocId: string | null
  onClose: () => void
  onSave: (values: CardFormValues) => void
}) {
  const [front, setFront] = useState(initialCard?.front ?? "")
  const [back, setBack] = useState(initialCard?.back ?? "")
  const [example, setExample] = useState(initialCard?.example ?? "")
  const [docId, setDocId] = useState(
    initialCard?.citation?.documentId ?? initialCard?.documentId ?? defaultDocId ?? "",
  )
  const [pageNumber, setPageNumber] = useState(
    String(initialCard?.citation?.pageNumber ?? 1),
  )

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!front.trim() || !back.trim()) return
        const parsedPage = Math.max(1, Number.parseInt(pageNumber, 10) || 1)
        onSave({
          front: front.trim(),
          back: back.trim(),
          example: example.trim(),
          documentId: docId || null,
          pageNumber: parsedPage,
        })
      }}
      className="space-y-3.5"
    >
      <div className="space-y-1.5">
        <label htmlFor="fc-edit-front" className="block text-xs font-medium text-[#647C79]">
          Mặt trước (Thuật ngữ / Câu hỏi / Từ vựng)
        </label>
        <Textarea
          id="fc-edit-front"
          required
          rows={2}
          value={front}
          onChange={(e) => setFront(e.target.value)}
          placeholder="Nhập nội dung mặt trước..."
          className="text-sm"
        />
      </div>

      <div className="space-y-1.5">
        <label htmlFor="fc-edit-back" className="block text-xs font-medium text-[#647C79]">
          Mặt sau (Định nghĩa / Đáp án / Nghĩa)
        </label>
        <Textarea
          id="fc-edit-back"
          required
          rows={3}
          value={back}
          onChange={(e) => setBack(e.target.value)}
          placeholder="Nhập nội dung mặt sau..."
          className="text-sm"
        />
      </div>

      <div className="space-y-1.5">
        <label htmlFor="fc-edit-example" className="block text-xs font-medium text-[#647C79]">
          Ví dụ minh họa / Ghi chú thêm (không bắt buộc)
        </label>
        <Textarea
          id="fc-edit-example"
          rows={2}
          value={example}
          onChange={(e) => setExample(e.target.value)}
          placeholder="VD: Câu ví dụ thực tế hoặc ngữ cảnh áp dụng..."
          className="text-xs"
        />
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="sm:col-span-2 space-y-1.5">
          <label htmlFor="fc-edit-doc" className="block text-xs font-medium text-[#647C79]">
            Tài liệu nguồn liên kết
          </label>
          <Select
            id="fc-edit-doc"
            value={docId}
            onChange={(e) => setDocId(e.target.value)}
            className="text-xs"
          >
            <option value="">Không gắn tài liệu cụ thể</option>
            {documents.map((d) => (
              <option key={d.id} value={d.id}>
                {d.fileName}
              </option>
            ))}
          </Select>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="fc-edit-page" className="block text-xs font-medium text-[#647C79]">
            Số trang
          </label>
          <Input
            id="fc-edit-page"
            type="number"
            min={1}
            value={pageNumber}
            onChange={(e) => setPageNumber(e.target.value)}
            className="text-xs"
          />
        </div>
      </div>

      <div className="flex justify-end gap-2 pt-2 border-t border-[#DCE7E4]">
        <Button type="button" variant="outline" size="sm" onClick={onClose}>
          Hủy
        </Button>
        <Button
          type="submit"
          size="sm"
          disabled={!front.trim() || !back.trim()}
          className="bg-[#087F73] hover:bg-[#076b61] text-white"
        >
          {initialCard ? "Lưu thay đổi" : "Thêm vào bộ thẻ"}
        </Button>
      </div>
    </form>
  )
}
