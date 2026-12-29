import {
  Compass,
  FileQuestion,
  FileText,
  Layers,
  Quote,
  Search,
  type LucideIcon,
} from "lucide-react"
import type { ChatMessage, KnowledgeDocument } from "@/types"

export type StudyFromMessageKind =
  | "summary"
  | "quiz"
  | "flashcards"
  | "mindmap"
  | "plan"

export interface ChatSuggestionCard {
  icon: LucideIcon
  title: string
  description: string
  prompt: string
}

export function parseMessageSuggestions(rawContent: string): {
  mainContent: string
  suggestions: string[]
} {
  if (!rawContent) return { mainContent: "", suggestions: [] }
  const separator = "---GỢI Ý TIẾP THEO---"
  const idx = rawContent.indexOf(separator)
  if (idx === -1) {
    const streamTrim = rawContent.replace(/\n+---(?:G(?:Ợ(?:I(?: (?:\w*)?)?)?)?)?$/i, "")
    return { mainContent: streamTrim, suggestions: [] }
  }
  const mainContent = rawContent.slice(0, idx).trimEnd()
  const rawSuggestions = rawContent.slice(idx + separator.length).trim()
  const suggestions = rawSuggestions
    .split("\n")
    .map((line) =>
      line.replace(/^[-*•\s]*(?:\[?\d+[\]).:]\s*)?/, "").trim(),
    )
    .filter((line) => line.length > 3 && line.length < 150 && !line.startsWith("---"))
    .slice(0, 3)

  return { mainContent, suggestions }
}

export function findPrecedingUserPrompt(
  messages: ChatMessage[] | undefined,
  assistantMsgId: string,
): string | null {
  if (!messages || messages.length === 0) return null
  const idx = messages.findIndex((m) => m.id === assistantMsgId)
  if (idx <= 0) {
    const lastUser = [...messages].reverse().find((m) => m.role === "user")
    return lastUser?.content ?? null
  }
  for (let i = idx - 1; i >= 0; i -= 1) {
    if (messages[i].role === "user") return messages[i].content
  }
  return null
}

export function buildSuggestionCards(
  readyDocs: KnowledgeDocument[],
  workspaceDocuments: KnowledgeDocument[],
): ChatSuggestionCard[] {
  const firstDoc = readyDocs[0] || workspaceDocuments[0]
  const secondDoc = readyDocs[1] || workspaceDocuments[1]

  if (firstDoc && secondDoc) {
    return [
      {
        icon: FileText,
        title: "Tóm tắt ý chính",
        description: `Rút trích các luận điểm cốt lõi trong ${firstDoc.fileName}.`,
        prompt: `Tóm tắt các luận điểm cốt lõi trong tài liệu "${firstDoc.fileName}" kèm trích dẫn số trang.`,
      },
      {
        icon: Layers,
        title: "Đối chiếu tài liệu",
        description: "So sánh điểm chung & khác biệt giữa 2 tài liệu.",
        prompt: `Đối chiếu và so sánh các ý chính giữa "${firstDoc.fileName}" và "${secondDoc.fileName}".`,
      },
      {
        icon: Compass,
        title: "Thuật ngữ trọng tâm",
        description: "Giải thích các khái niệm quan trọng nhất.",
        prompt: "Liệt kê và định nghĩa các thuật ngữ kỹ thuật trọng tâm trong kho tài liệu này.",
      },
      {
        icon: FileQuestion,
        title: "Bộ câu hỏi ôn tập",
        description: "Tạo 5 câu hỏi kiểm tra kèm đáp án đối chiếu.",
        prompt: "Tạo 5 câu hỏi ôn tập kèm đáp án dựa trên các tài liệu đã tải lên.",
      },
    ]
  }

  if (firstDoc) {
    return [
      {
        icon: FileText,
        title: "Tóm tắt nội dung",
        description: `Tổng quan ý chính từ ${firstDoc.fileName}.`,
        prompt: `Tóm tắt nội dung chính trong tài liệu "${firstDoc.fileName}" kèm trích dẫn.`,
      },
      {
        icon: Compass,
        title: "Phân tích phát hiện",
        description: "Các kết luận quan trọng nhất được nêu trong tài liệu.",
        prompt: `Những kết luận hoặc phương pháp quan trọng nhất trong "${firstDoc.fileName}" là gì?`,
      },
      {
        icon: Search,
        title: "Định nghĩa khái niệm",
        description: "Tra cứu các thuật ngữ chuyên ngành có trong tệp.",
        prompt: `Giải thích các thuật ngữ chuyên ngành xuất hiện trong "${firstDoc.fileName}".`,
      },
      {
        icon: FileQuestion,
        title: "Câu hỏi kiểm tra",
        description: "Đặt câu hỏi trắc nghiệm tự ôn tập.",
        prompt: `Đặt 5 câu hỏi ôn tập từ nội dung của "${firstDoc.fileName}".`,
      },
    ]
  }

  return [
    {
      icon: FileText,
      title: "Tóm tắt tài liệu",
      description: "Tóm tắt nhanh những ý quan trọng nhất trong không gian này.",
      prompt: "Tóm tắt nhanh các ý chính trong không gian làm việc này.",
    },
    {
      icon: Compass,
      title: "Giải thích khái niệm",
      description: "Giải thích dễ hiểu các thuật ngữ khó trong tài liệu.",
      prompt: "Giải thích dễ hiểu các khái niệm và thuật ngữ quan trọng trong tài liệu của tôi.",
    },
    {
      icon: Quote,
      title: "Tìm thông tin kèm nguồn",
      description: "Trả lời câu hỏi và chỉ rõ đoạn trích trong tài liệu gốc.",
      prompt: "Hãy trả lời câu hỏi dựa trên tài liệu của tôi và chỉ rõ nguồn trích dẫn.",
    },
    {
      icon: FileQuestion,
      title: "Gợi ý lộ trình ôn tập",
      description: "Lập kế hoạch đọc hiểu và ghi chú theo từng bước.",
      prompt: "Gợi ý kế hoạch đọc hiểu và ghi chú hiệu quả cho tài liệu hiện tại.",
    },
  ]
}
