import type {
  AIMode,
  ChatActionArtifact,
  ChatMessage,
  Citation,
  Conversation,
  KnowledgeDocument,
  ReasoningMode,
  ReasoningStepTrace,
} from "@/types"
import { queryChat, type ChatResult } from "@/services/api"
import { authHeaders, clearSession } from "@/services/auth-service"
import { nowIso, uid } from "@/utils/format"
import { toSafeHttpUrl } from "@/utils/url"

class AuthSessionExpiredError extends Error {
  constructor(message = "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.") {
    super(message)
    this.name = "AuthSessionExpiredError"
  }
}

export class BackendHttpError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.name = "BackendHttpError"
    this.status = status
  }
}

async function parseBackendHttpError(res: Response): Promise<string> {
  let rawText = ""
  try {
    rawText = (await res.text()).trim()
  } catch {
    rawText = ""
  }
  if (rawText) {
    try {
      const parsed = JSON.parse(rawText) as { detail?: unknown; message?: unknown }
      if (typeof parsed.detail === "string" && parsed.detail.trim()) {
        return parsed.detail.trim()
      }
      if (Array.isArray(parsed.detail)) {
        const joined = parsed.detail
          .map((item) =>
            typeof item === "object" && item && "msg" in item ? String(item.msg) : String(item),
          )
          .filter(Boolean)
          .join("; ")
        if (joined) return joined
      }
      if (typeof parsed.message === "string" && parsed.message.trim()) {
        return parsed.message.trim()
      }
    } catch {
      // Phản hồi lỗi không phải JSON — giữ nguyên chuỗi lỗi thật từ backend
    }
    return rawText
  }
  return `Lỗi máy chủ AI (HTTP ${res.status})`
}

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? ""

/**
 * Thông tin mô tả từng chế độ AI (Auto, Local, Web, Hybrid)
 */
export interface AIModeDescriptor {
  id: AIMode
  label: string
  shortHint: string
  description: string
  requiresWebPermission?: boolean
  backendIntegrated: boolean
}

export const AI_MODE_DESCRIPTORS: AIModeDescriptor[] = [
  {
    id: "auto",
    label: "Tự động",
    shortHint: "Tự động chọn cách tìm kiếm phù hợp",
    description:
      "Tự động ưu tiên tìm trong tài liệu cá nhân và chọn nguồn phù hợp nhất theo câu hỏi.",
    backendIntegrated: true,
  },
  {
    id: "local",
    label: "Tài liệu cá nhân",
    shortHint: "Chỉ tìm trong tài liệu đã tải lên",
    description:
      "Chỉ tìm câu trả lời trong các tài liệu và ghi chú của bạn. Không gửi dữ liệu ra Internet.",
    backendIntegrated: true,
  },
  {
    id: "web",
    label: "Internet",
    shortHint: "Tìm thông tin trên Internet",
    description:
      "Mở rộng tìm kiếm thông tin từ các nguồn trên Internet.",
    requiresWebPermission: true,
    backendIntegrated: true,
  },
  {
    id: "hybrid",
    label: "Kết hợp",
    shortHint: "Tài liệu cá nhân + Internet",
    description:
      "Kết hợp nội dung từ tài liệu cá nhân với thông tin trên Internet để đối chiếu.",
    requiresWebPermission: true,
    backendIntegrated: true,
  },
]

/**
 * Cấu hình lựa chọn Model với nhãn thân thiện cho người dùng
 */
export interface AIModelOption {
  id: string
  label: string
  provider: "ollama-local" | "cloud-api"
  description: string
}

export const AI_MODEL_OPTIONS: AIModelOption[] = [
  {
    id: "auto",
    label: "Tự động (Thông minh)",
    provider: "ollama-local",
    description: "Tự chọn model tối ưu theo phần cứng và độ khó câu hỏi.",
  },
  {
    id: "gemma3:4b",
    label: "Gemma 3 4B · Tiếng Việt chuẩn & Vision",
    provider: "ollama-local",
    description: "Diễn đạt tiếng Việt tự nhiên, không rò tiếng Trung/Hàn, hỗ trợ đọc ảnh trực tiếp và vừa khít 4GB VRAM.",
  },
  {
    id: "qwen2.5:3b",
    label: "Nhanh & Nhẹ (Qwen 3B · Eco)",
    provider: "ollama-local",
    description: "Tối ưu cho máy yếu/4GB VRAM — phản hồi rất nhanh.",
  },
  {
    id: "qwen2.5:7b",
    label: "Chính xác sâu (Qwen 7B)",
    provider: "ollama-local",
    description: "Chất lượng ngôn ngữ & suy luận cao hơn cho tài liệu phức tạp.",
  },
  {
    id: "llama3.2:3b",
    label: "Đa năng (Llama 3.2)",
    provider: "ollama-local",
    description: "Phù hợp để tóm tắt ngắn gọn và đối chiếu thông tin.",
  },
]

/**
 * Gợi ý câu hỏi mẫu hiển thị ở Empty State
 */
export interface ChatPromptSuggestion {
  id: string
  title: string
  prompt: string
  category: string
  recommendedMode: AIMode
}

export const CHAT_PROMPT_SUGGESTIONS: ChatPromptSuggestion[] = [
  {
    id: "sug-hybrid-rag",
    title: "So sánh Hybrid RAG và Vector Search",
    prompt:
      "Hybrid RAG khác vector search thuần túy như thế nào? Hãy trình bày kèm bảng so sánh và ví dụ công thức RRF.",
    category: "Kiến trúc RAG",
    recommendedMode: "auto",
  },
  {
    id: "sug-citation",
    title: "Cấu trúc Citation & Kiểm chứng bằng chứng",
    prompt:
      "Citation trong hệ thống cần những trường dữ liệu nào để người dùng kiểm chứng được đoạn trích gốc?",
    category: "Kiểm chứng nguồn",
    recommendedMode: "local",
  },
  {
    id: "sug-privacy",
    title: "Nguyên tắc Local-first & Quyền Web Search",
    prompt:
      "Khi nào hệ thống được phép dùng Web Search và nguyên tắc bảo mật dữ liệu cá nhân hoạt động ra sao?",
    category: "Quyền riêng tư",
    recommendedMode: "local",
  },
  {
    id: "sug-pipeline",
    title: "Tóm tắt Pipeline xử lý tài liệu 6 bước",
    prompt:
      "Hãy tóm tắt quy trình 6 bước từ Upload đến Index và đoạn mã cấu hình chunking mẫu.",
    category: "Xử lý tài liệu",
    recommendedMode: "auto",
  },
]

export interface StreamProgressPayload {
  stage?: string
  stageLabel?: string
  citations?: Citation[]
  reasoningStep?: ReasoningStepTrace
  actionArtifact?: ChatActionArtifact | null
}

/**
 * Interface chuẩn cho yêu cầu gửi tin nhắn AI Chat
 */
export interface SendChatRequest {
  conversationId: string
  workspaceId: string
  notebookScopeId?: string | null
  attachedDocumentIds?: string[]
  query: string
  mode: AIMode
  reasoningMode?: ReasoningMode
  modelId: string
  backendOnline: boolean
  contextDocuments?: KnowledgeDocument[]
  selectedDocumentId?: string
  history?: Array<{ role: "user" | "assistant"; content: string }>
  imageBase64?: string
  imageMimeType?: "image/png" | "image/jpeg" | "image/webp"
  bypassCache?: boolean
  signal?: AbortSignal
  onStreamChunk?: (partialContent: string) => void
  onStreamProgress?: (progress: StreamProgressPayload) => void
}

export function mapBackendCitations(rawCitations: ChatResult["citations"] = []): Citation[] {
  return rawCitations.map((c, i) => {
    const rawName = c.document_name ?? (c as any).title
    let docName = rawName
    const rawUrl =
      (c as any).url ??
      (c.document_id ? undefined : c.document_name?.startsWith("http") ? c.document_name : undefined)
    const url = toSafeHttpUrl(rawUrl) ?? undefined
    if (!docName || docName.toLowerCase() === "nguồn web" || docName.toLowerCase() === "web") {
      if (url) {
        try {
          docName = new URL(url).hostname.replace(/^www\./, "")
        } catch {
          docName = "Nguồn Web"
        }
      } else {
        docName = c.document_id ? "Tài liệu" : "Nguồn Web"
      }
    }

    return {
      refId: c.ref_id ?? i + 1,
      documentId: c.document_id ?? null,
      documentName: docName,
      pageNumber: c.page_number ?? null,
      pageLabel: c.page_label ?? (c.page_number != null ? `Trang ${c.page_number}` : null),
      chunkIndex: c.chunk_index ?? null,
      snippet: c.snippet ?? "",
      fullText: c.full_text ?? (c as any).fullText ?? c.snippet ?? "",
      sourceKind: (c.document_id ? "local" : "web") as "local" | "web",
      url,
    }
  })
}

/**
 * Kết quả chuẩn hóa trả về từ Chat Service
 */
export interface SendChatResponse {
  message: ChatMessage
}

/**
 * Interface chuẩn bị cho đồng bộ lịch sử hội thoại với Backend trong tương lai
 */
export interface ConversationHistoryService {
  listConversations: (workspaceId: string) => Promise<Conversation[]>
  createConversation: (workspaceId: string, title?: string) => Promise<Conversation>
  renameConversation: (conversationId: string, title: string) => Promise<void>
  deleteConversation: (conversationId: string) => Promise<void>
}

export function getModeDescriptor(mode: AIMode): AIModeDescriptor {
  return AI_MODE_DESCRIPTORS.find((m) => m.id === mode) ?? AI_MODE_DESCRIPTORS[0]
}

/**
 * Thử gọi endpoint streaming thật nếu backend hỗ trợ `/api/v1/chat/stream`
 * Nếu endpoint không tồn tại (404/405), fallback về `/api/v1/chat/query` chuẩn.
 */
async function tryStreamOrQueryBackend(
  req: SendChatRequest,
): Promise<{ result: ChatResult & { action_result?: ChatActionArtifact | null; reasoning_steps?: ReasoningStepTrace[] }; streamed: boolean }> {
  const res = await fetch(`${API_BASE}/api/v1/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream, application/x-ndjson, application/json",
      ...authHeaders(),
    },
    body: JSON.stringify({
      conversation_id: req.conversationId,
      workspace_id: req.workspaceId,
      notebook_id: req.notebookScopeId ?? undefined,
      document_ids: req.attachedDocumentIds?.length ? req.attachedDocumentIds : undefined,
      query: req.query,
      model: req.modelId,
      mode: req.mode,
      reasoning_mode: req.reasoningMode ?? "auto",
      selected_document_id: req.selectedDocumentId ?? undefined,
      history: req.history?.length ? req.history.slice(-10) : undefined,
      image_base64: req.imageBase64 ?? undefined,
      image_mime_type: req.imageMimeType ?? undefined,
      bypass_cache: req.bypassCache ? true : undefined,
    }),
    signal: req.signal,
  })

  if (res.status === 401) {
    clearSession()
    throw new AuthSessionExpiredError()
  }

  // Chỉ fallback sang /api/v1/chat/query khi endpoint /stream chưa tồn tại (404/405).
  // Mọi lỗi 4xx/5xx khác (400, 403, 422, 429, 500...) phải báo thẳng để tránh double-submit LLM.
  if (!res.ok && res.status !== 404 && res.status !== 405) {
    throw new BackendHttpError(await parseBackendHttpError(res), res.status)
  }

  const contentType = (res.headers.get("content-type") ?? "").toLowerCase()
  const isSse = contentType.includes("text/event-stream")
  const isNdjson = contentType.includes("application/x-ndjson")

  if (res.ok && res.body && (isSse || isNdjson)) {
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let accumulated = ""
    let lineBuffer = ""
    let citations: ChatResult["citations"] = []
    let actionResult: ChatActionArtifact | null = null
    const reasoningSteps: ReasoningStepTrace[] = []
    let engine = "backend_stream"
    let modelUsed = req.modelId
    let latencySeconds: number | undefined

    const processSseLine = (rawLine: string) => {
      const trimmed = rawLine.trim()
      if (!trimmed || trimmed.startsWith(":")) return
      let cleaned = trimmed
      if (isSse) {
        if (!trimmed.startsWith("data:")) return
        cleaned = trimmed.slice(5).trim()
      } else if (trimmed.startsWith("data:")) {
        cleaned = trimmed.slice(5).trim()
      }
      if (!cleaned || cleaned === "[DONE]") return

      let parsed: {
        delta?: string
        answer?: string
        error?: string
        citations?: ChatResult["citations"]
        engine?: string
        model_used?: string
        latency_seconds?: number
        stage?: string
        stage_label?: string
        reasoning_step?: ReasoningStepTrace
        action_result?: ChatActionArtifact | null
      }
      try {
        parsed = JSON.parse(cleaned)
      } catch {
        // Bỏ qua dòng SSE/JSON không hợp lệ — tuyệt đối không nối rác giao thức vào câu trả lời AI
        return
      }

      if (typeof parsed.error === "string" && parsed.error.trim() && !accumulated) {
        throw new BackendHttpError(parsed.error.trim(), 500)
      }

      let hasProgress = false
      if (Array.isArray(parsed.citations)) {
        citations = parsed.citations
        hasProgress = true
      }
      if (parsed.reasoning_step) {
        reasoningSteps.push(parsed.reasoning_step)
        hasProgress = true
      }
      if (parsed.action_result) {
        actionResult = parsed.action_result
        hasProgress = true
      }
      if (parsed.stage || parsed.stage_label) {
        hasProgress = true
      }
      if (hasProgress) {
        req.onStreamProgress?.({
          stage: parsed.stage,
          stageLabel: parsed.stage_label,
          citations: Array.isArray(parsed.citations) ? mapBackendCitations(parsed.citations) : undefined,
          reasoningStep: parsed.reasoning_step,
          actionArtifact: parsed.action_result ?? undefined,
        })
      }
      if (typeof parsed.delta === "string") {
        accumulated += parsed.delta
        req.onStreamChunk?.(accumulated)
      } else if (typeof parsed.answer === "string") {
        accumulated = parsed.answer
        req.onStreamChunk?.(accumulated)
      }
      if (parsed.engine) engine = parsed.engine
      if (parsed.model_used) modelUsed = parsed.model_used
      if (typeof parsed.latency_seconds === "number") latencySeconds = parsed.latency_seconds
    }

    try {
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        lineBuffer += decoder.decode(value, { stream: true })
        const lines = lineBuffer.split("\n")
        lineBuffer = lines.pop() ?? ""
        for (const rawLine of lines) {
          processSseLine(rawLine)
        }
      }
      lineBuffer += decoder.decode()
      if (lineBuffer.trim()) {
        for (const tailLine of lineBuffer.split("\n")) {
          processSseLine(tailLine)
        }
      }
    } finally {
      reader.releaseLock()
    }

    return {
      result: {
        answer: accumulated,
        citations,
        engine,
        model_used: modelUsed,
        latency_seconds: latencySeconds,
        action_result: actionResult,
        reasoning_steps: reasoningSteps,
      },
      streamed: true,
    }
  }

  if (res.ok && contentType.includes("application/json")) {
    const data = (await res.json()) as ChatResult
    return { result: data, streamed: false }
  }

  if (req.signal?.aborted) {
    throw new DOMException("Đã hủy yêu cầu.", "AbortError")
  }

  const queryRes = await fetch(`${API_BASE}/api/v1/chat/query`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({
      conversation_id: req.conversationId,
      workspace_id: req.workspaceId,
      notebook_id: req.notebookScopeId ?? undefined,
      document_ids: req.attachedDocumentIds?.length ? req.attachedDocumentIds : undefined,
      query: req.query,
      model: req.modelId,
      mode: req.mode,
      reasoning_mode: req.reasoningMode ?? "auto",
      history: req.history?.length ? req.history.slice(-10) : undefined,
      image_base64: req.imageBase64 ?? undefined,
      image_mime_type: req.imageMimeType ?? undefined,
      bypass_cache: req.bypassCache ? true : undefined,
    }),
    signal: req.signal,
  })

  if (queryRes.status === 401) {
    clearSession()
    throw new AuthSessionExpiredError()
  }

  if (!queryRes.ok) {
    throw new BackendHttpError(await parseBackendHttpError(queryRes), queryRes.status)
  }

  const data = (await queryRes.json()) as ChatResult
  return { result: data, streamed: false }
}

/**
 * Tạo phản hồi mô phỏng có cấu trúc Markdown đầy đủ (heading, list, bảng, inline code, code block)
 * và ghi chú minh bạch đây là dữ liệu mô phỏng (không phải LLM thật).
 */
export function generateMockChatResponse(req: SendChatRequest): ChatMessage {
  const q = req.query.toLowerCase()
  const attachedDocs = (req.contextDocuments ?? []).filter((d) =>
    req.attachedDocumentIds?.includes(d.id),
  )

  const attachedNote =
    attachedDocs.length > 0
      ? `\n\n> **Phạm vi tài liệu đính kèm:** Đang ưu tiên đối chiếu trên ${attachedDocs.map((d) => `\`${d.fileName}\``).join(", ")}.`
      : ""

  let content = ""
  let citations: Citation[] = []

  if (q.includes("lỗi") || q.includes("error_test")) {
    throw new Error("Mô phỏng lỗi kết nối dịch vụ AI để kiểm thử trạng thái Error trên giao diện.")
  }

  if (req.mode === "web" || req.mode === "hybrid") {
    content = `## Kết quả tổng hợp (${req.mode === "hybrid" ? "Hybrid: Kho cá nhân + Web" : "Web Mode"} — Mô phỏng)

Hiện tại chế độ **${req.mode.toUpperCase()}** chỉ lưu lựa chọn trên giao diện và sử dụng dữ liệu mẫu để minh họa cấu trúc hiển thị (chưa kết nối Web Search API hay chuyển đổi model thực tế).${attachedNote}

### 1. Điểm chính từ tài liệu nội bộ & nguồn đối chiếu
- **Kho tri thức cá nhân (\`Local Index\`):** Giữ vai trò nguồn chuẩn xác thực cho các khái niệm nội bộ [1].
- **Nguồn Web mở rộng (\`Web Snippet\`):** Bổ sung thông tin tham khảo bên ngoài khi kho cá nhân chưa có dữ liệu [2].

### 2. Bảng phân tách nguồn dữ liệu

| Tiêu chí | Kho cá nhân (Local) | Nguồn trực tuyến (Web) |
| :--- | :--- | :--- |
| **Độ tin cậy trích dẫn** | Kiểm chứng tới từng trang & chunk | Phụ thuộc vào URL nguồn |
| **Quyền riêng tư** | Lưu trữ hoàn toàn trên máy | Gửi truy vấn tìm kiếm ra ngoài |
| **Trạng thái tích hợp** | Hỗ trợ qua \`/api/v1/chat/query\` | Đang hiển thị mẫu UI (\`mock\`) |

### 3. Cấu hình truy vấn minh họa

\`\`\`json
{
  "mode": "${req.mode}",
  "model": "${req.modelId}",
  "web_search_integrated": false,
  "attached_documents": ${JSON.stringify(req.attachedDocumentIds ?? [])}
}
\`\`\``

    citations = [
      {
        refId: 1,
        documentId: "doc_hybrid_rag",
        documentName: "Hybrid-RAG-Survey.pdf",
        pageNumber: 3,
        chunkIndex: 4,
        snippet:
          "Hybrid Retrieval-Augmented Generation (Hybrid RAG) kết hợp hai kênh truy xuất dense và sparse.",
        sourceKind: "local",
        highlight: "kết hợp hai kênh truy xuất",
      },
      {
        refId: 2,
        documentId: null,
        documentName: "docs.example.org/rag-architecture (Mô phỏng Web)",
        pageNumber: null,
        chunkIndex: null,
        snippet:
          "Nguồn web mô phỏng dùng để kiểm thử giao diện hiển thị trích dẫn trực tuyến.",
        sourceKind: "web",
        url: "https://example.org/rag-architecture",
      },
    ]
  } else if (q.includes("citation") || q.includes("kiểm chứng") || q.includes("trường")) {
    content = `## Cấu trúc Citation để kiểm chứng bằng chứng

Để một câu trả lời trong **Knowledge AI** có thể kiểm chứng được (verifiable), mỗi trích dẫn \`[1]\` cần ánh xạ tường minh về đoạn văn bản gốc trong kho tri thức [1].${attachedNote}

### Các trường thông tin bắt buộc
1. **Định danh tham chiếu (\`refId\`):** Số thứ tự hiển thị ngay trong văn bản (ví dụ \`[1]\`, \`[2]\`).
2. **Thông tin tài liệu gốc (\`documentId\`, \`documentName\`):** Liên kết trực tiếp sang trình đọc tài liệu.
3. **Vị trí trích xuất (\`pageNumber\`, \`chunkIndex\`):** Giúp định vị trang và đoạn văn cụ thể.
4. **Đoạn bằng chứng (\`snippet\`):** Trích nguyên văn đoạn văn bản được retriever trả về.

| Trường dữ liệu | Kiểu | Mục đích hiển thị trên UI |
| :--- | :--- | :--- |
| \`refId\` | \`number\` | Nút chip \`[1]\` tương tác trong bài viết |
| \`pageNumber\` | \`number \\| null\` | Điều hướng nhanh tới trang tài liệu |
| \`chunkIndex\` | \`number \\| null\` | Tô sáng chunk trong Source Viewer |
| \`snippet\` | \`string\` | Hiển thị nguyên văn trong Citation Panel |

\`\`\`typescript
interface Citation {
  refId: number
  documentId: string | null
  documentName: string
  pageNumber: number | null
  chunkIndex: number | null
  snippet: string
}
\`\`\``

    citations = [
      {
        refId: 1,
        documentId: "doc_citation",
        documentName: "Citation-and-Evidence.md",
        pageNumber: 1,
        chunkIndex: 2,
        snippet:
          "Câu trả lời cần gắn citation [1] với tên tài liệu, số trang và đoạn evidence. Nếu không đủ bằng chứng, hệ thống phải nêu rõ thay vì khẳng định.",
        sourceKind: "local",
        highlight: "tên tài liệu, số trang và đoạn evidence",
      },
    ]
  } else if (q.includes("pipeline") || q.includes("6 bước") || q.includes("chunk")) {
    content = `## Quy trình xử lý tài liệu 6 bước (Ingestion Pipeline)

Trước khi có thể truy xuất trong AI Chat, mọi tài liệu đều đi qua pipeline chuẩn hóa gồm **6 giai đoạn** tuần tự [1]:${attachedNote}

- **Bước 1 — Upload:** Tiếp nhận tệp (\`.pdf\`, \`.docx\`, \`.pptx\`, \`.txt\`, \`.md\`) và kiểm tra định dạng.
- **Bước 2 — Extract:** Trích xuất văn bản thô và thông tin số trang.
- **Bước 3 — Clean:** Loại bỏ ký tự nhiễu, chuẩn hóa khoảng trắng và bảng biểu.
- **Bước 4 — Chunk:** Chia văn bản thành các đoạn có độ gối (\`chunk_overlap\`) để giữ ngữ cảnh.
- **Bước 5 — Embed:** Tạo vector biểu diễn ngữ nghĩa bằng mô hình embedding.
- **Bước 6 — Index:** Lưu vào chỉ mục kép (Vector Index + BM25 FTS5).

| Bước | Đầu vào | Đầu ra |
| :--- | :--- | :--- |
| \`Extract → Clean\` | Tệp nhị phân / văn bản | Văn bản sạch theo trang |
| \`Chunk → Embed\` | Văn bản sạch | Danh sách chunks + dense vectors |
| \`Index\` | Chunks + Vectors | Chỉ mục sẵn sàng cho Hybrid RAG |

\`\`\`python
# Ví dụ cấu hình chia đoạn (Chunking) chuẩn bị cho Hybrid RAG
chunk_config = {
    "chunk_size": 512,
    "chunk_overlap": 64,
    "separators": ["\\n\\n", "\\n", ". ", " "]
}
\`\`\``

    citations = [
      {
        refId: 1,
        documentId: "doc_hybrid_rag",
        documentName: "Hybrid-RAG-Survey.pdf",
        pageNumber: 2,
        chunkIndex: 2,
        snippet:
          "Hybrid Retrieval-Augmented Generation (Hybrid RAG) kết hợp hai kênh truy xuất sau khi tài liệu được trích xuất, chia đoạn và lập chỉ mục.",
        sourceKind: "local",
        highlight: "kết hợp hai kênh truy xuất",
      },
    ]
  } else {
    content = `## Phân tích câu hỏi với Hybrid RAG

Trong hệ thống **Personal Knowledge**, phương pháp **Hybrid RAG** kết hợp hai kênh truy xuất bổ trợ lẫn nhau trước khi đưa ngữ cảnh vào mô hình ngôn ngữ [1][2]:${attachedNote}

### 1. Hai kênh truy xuất cốt lõi
- **Dense Retrieval (\`Vector Search\`):** Mã hóa câu hỏi và đoạn văn thành vector ngữ nghĩa, giúp bắt đúng ý ngay cả khi người dùng dùng từ đồng nghĩa.
- **Sparse Retrieval (\`BM25 / FTS5\`):** Khớp từ khóa chính xác cho tên riêng, mã lỗi, ký hiệu toán học hoặc thuật ngữ chuyên ngành.

### 2. Bảng so sánh hiệu quả truy xuất

| Phương pháp | Ưu điểm chính | Hạn chế khi dùng đơn lẻ |
| :--- | :--- | :--- |
| **Vector Search** | Hiểu ngữ nghĩa, câu hỏi tự nhiên | Dễ trượt mã hiệu, từ khóa hiếm |
| **BM25 (Lexical)** | Chính xác tuyệt đối với từ khóa | Không hiểu từ đồng nghĩa / diễn đạt khác |
| **Hybrid RAG + Rerank** | Cân bằng cả ngữ nghĩa lẫn từ khóa | Cần thêm bước hợp nhất \`RRF\` |

### 3. Công thức hợp nhất Reciprocal Rank Fusion (RRF)

\`\`\`python
def compute_rrf_score(ranks: list[int], k: int = 60) -> float:
    """Hợp nhất thứ hạng từ Dense Retriever và BM25 Retriever."""
    return sum(1.0 / (k + rank) for rank in ranks)
\`\`\`

> **Lưu ý minh bạch:** Phản hồi này đang được tạo từ \`chat-service\` ở chế độ **mô phỏng (Mock Data)** để kiểm thử giao diện Markdown và Citation — chưa phải câu trả lời sinh từ LLM thật.`

    citations = [
      {
        refId: 1,
        documentId: "doc_hybrid_rag",
        documentName: "Hybrid-RAG-Survey.pdf",
        pageNumber: 3,
        chunkIndex: 4,
        snippet:
          "Kênh dense (vector search) mã hóa câu hỏi và đoạn văn thành vector ngữ nghĩa. Kênh sparse (BM25 / FTS5) khớp từ khóa chính xác.",
        sourceKind: "local",
        highlight: "vector ngữ nghĩa",
      },
      {
        refId: 2,
        documentId: "doc_hybrid_rag",
        documentName: "Hybrid-RAG-Survey.pdf",
        pageNumber: 5,
        chunkIndex: 8,
        snippet:
          "Reciprocal Rank Fusion (RRF) gộp hai danh sách xếp hạng. Sau đó Cross-Encoder Reranker chấm lại cặp (câu hỏi, đoạn văn) để loại nhiễu.",
        sourceKind: "local",
        highlight: "Reciprocal Rank Fusion (RRF)",
      },
    ]
  }

  const modeInfo = getModeDescriptor(req.mode)
  const fallbackReason = !req.backendOnline
    ? `Backend chưa kết nối — Đang hiển thị dữ liệu mô phỏng (chưa gọi LLM "${req.modelId}" thật).`
    : !modeInfo.backendIntegrated
      ? `Chế độ ${modeInfo.label} chưa tích hợp API thực tế — Lựa chọn "${modeInfo.label}" chỉ lưu trên UI và hiển thị phản hồi mô phỏng.`
      : undefined

  return {
    id: uid("msg"),
    role: "assistant",
    content,
    createdAt: nowIso(),
    citations,
    modeRequested: req.mode,
    modeUsed: req.mode === "auto" ? "local" : req.mode,
    modelId: req.modelId,
    engine: "mock_service",
    isMock: true,
    streaming: false,
    fallbackReason,
    attachedDocumentIds: req.attachedDocumentIds,
    notebookScopeId: req.notebookScopeId ?? null,
  }
}

/**
 * Hàm dịch vụ chính xử lý gửi câu hỏi AI Chat
 */
export async function sendChatMessageService(req: SendChatRequest): Promise<SendChatResponse> {
  if (req.signal?.aborted) {
    throw new DOMException("Đã hủy yêu cầu.", "AbortError")
  }

  // Luôn thử gọi backend thật trước
  const startedAt = typeof performance !== "undefined" ? performance.now() : Date.now()
  try {
    const { result } = await tryStreamOrQueryBackend(req)
    const citations: Citation[] = mapBackendCitations(result.citations ?? [])
    const fallbackElapsed = Number(
      (((typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAt) / 1000).toFixed(2),
    )

    return {
      message: {
        id: uid("msg"),
        role: "assistant",
        content: result.answer,
        createdAt: nowIso(),
        citations,
        modeRequested: req.mode,
        modeUsed: req.mode === "auto" ? "local" : req.mode,
        modelId: result.model_used ?? req.modelId,
        engine: result.engine ?? "backend_rag",
        latencySeconds: result.latency_seconds ?? fallbackElapsed,
        isMock: false,
        streaming: false,
        reasoningSteps: result.reasoning_steps?.length ? result.reasoning_steps : undefined,
        actionArtifact: result.action_result ?? undefined,
        attachedDocumentIds: req.attachedDocumentIds,
        notebookScopeId: req.notebookScopeId ?? null,
      },
    }
  } catch (backendError: unknown) {
    if (backendError instanceof DOMException && backendError.name === "AbortError") {
      throw backendError
    }
    if (backendError instanceof AuthSessionExpiredError) {
      throw backendError
    }
    if (backendError instanceof BackendHttpError) {
      throw backendError
    }
    // Chỉ hiển thị lỗi mất kết nối khi thực sự gặp lỗi mạng (backend offline)
    throw new Error(
      "Không thể kết nối đến máy chủ AI (Backend cổng 8000). Vui lòng đảm bảo server backend đang chạy."
    )
  }
}

// Giữ tham chiếu hàm queryChat để đảm bảo tương thích ngược với các module khác
export { queryChat }
