import type {
  AIMode,
  ChatActionArtifact,
  ChatMessage,
  Conversation,
} from "@/types"
import { MOCK_ANSWER } from "@/store/app-store"
import { nowIso, uid } from "@/utils/format"
import { request, type PaginatedResult } from "./client"

export async function fetchConversationsPage(
  workspaceId: string,
  options?: { limit?: number; offset?: number; signal?: AbortSignal },
): Promise<PaginatedResult<Conversation>> {
  const params = new URLSearchParams()
  if (options?.limit != null) params.set("limit", String(options.limit))
  if (options?.offset != null) params.set("offset", String(options.offset))
  const qs = params.toString() ? `?${params.toString()}` : ""
  const data = await request<{
    conversations: Array<Record<string, unknown>>
    total?: number
    limit?: number
    offset?: number
    has_more?: boolean
  }>(`/api/v1/workspaces/${workspaceId}/conversations${qs}`, {
    signal: options?.signal,
  })
  const items = (data.conversations ?? []).map((c) => ({
    id: String(c.id),
    workspaceId: String(c.workspaceId ?? workspaceId),
    notebookId: (c.notebookId as string | null) ?? null,
    title: String(c.title ?? "Cuộc trò chuyện mới"),
    updatedAt: String(c.updatedAt ?? nowIso()),
    messages: [],
  }))
  const offset = Number(data.offset ?? options?.offset ?? 0)
  const total = Number(data.total ?? offset + items.length)
  const limit = Number(data.limit ?? options?.limit ?? Math.max(items.length, 50))
  const hasMore = data.has_more != null ? Boolean(data.has_more) : offset + items.length < total
  return { items, total, limit, offset, hasMore }
}

export async function fetchConversations(
  workspaceId: string,
  signal?: AbortSignal,
): Promise<Conversation[]> {
  const page = await fetchConversationsPage(workspaceId, { limit: 100, offset: 0, signal })
  return page.items
}

export async function createConversationApi(
  workspaceId: string,
  title = "Cuộc trò chuyện mới",
  notebookId?: string | null,
): Promise<Conversation> {
  const data = await request<{ conversation: Record<string, unknown> }>(
    `/api/v1/workspaces/${workspaceId}/conversations`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, notebook_id: notebookId ?? null }),
    },
  )
  const c = data.conversation
  return {
    id: String(c.id),
    workspaceId: String(c.workspaceId ?? workspaceId),
    notebookId: (c.notebookId as string | null) ?? null,
    title: String(c.title ?? title),
    updatedAt: String(c.updatedAt ?? nowIso()),
    messages: [],
  }
}

export async function fetchConversationMessagesPage(
  conversationId: string,
  options?: { limit?: number; offset?: number; order?: "asc" | "desc"; signal?: AbortSignal },
): Promise<PaginatedResult<ChatMessage>> {
  const params = new URLSearchParams()
  if (options?.limit != null) params.set("limit", String(options.limit))
  if (options?.offset != null) params.set("offset", String(options.offset))
  if (options?.order) params.set("order", options.order)
  const qs = params.toString() ? `?${params.toString()}` : ""
  const data = await request<{
    messages: Array<Record<string, unknown>>
    total?: number
    limit?: number
    offset?: number
    has_more?: boolean
  }>(`/api/v1/conversations/${conversationId}/messages${qs}`, {
    signal: options?.signal,
  })
  const items = (data.messages ?? []).map((m) => ({
    id: String(m.id),
    role: (m.role as "user" | "assistant") || "user",
    content: String(m.content ?? ""),
    createdAt: String(m.createdAt ?? nowIso()),
    citations: (m.citations as ChatMessage["citations"]) ?? [],
    actionArtifact: (m.actionArtifact as ChatActionArtifact | undefined) ?? undefined,
    modeUsed: m.modeUsed as AIMode | undefined,
    latencySeconds: m.latencySeconds != null ? Number(m.latencySeconds) : undefined,
    modelId: m.modelId ? String(m.modelId) : undefined,
    streaming: false,
    isMock: false,
  }))
  const offset = Number(data.offset ?? options?.offset ?? 0)
  const total = Number(data.total ?? offset + items.length)
  const limit = Number(data.limit ?? options?.limit ?? Math.max(items.length, 100))
  const hasMore = data.has_more != null ? Boolean(data.has_more) : offset + items.length < total
  return { items, total, limit, offset, hasMore }
}

export async function fetchConversationMessages(
  conversationId: string,
  signal?: AbortSignal,
): Promise<ChatMessage[]> {
  const page = await fetchConversationMessagesPage(conversationId, {
    limit: 100,
    offset: 0,
    signal,
  })
  return page.items
}

export async function renameConversationApi(conversationId: string, title: string) {
  return request<{ message: string; title: string }>(`/api/v1/conversations/${conversationId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  })
}

export async function deleteConversationApi(conversationId: string) {
  return request<{ message: string }>(`/api/v1/conversations/${conversationId}`, {
    method: "DELETE",
  })
}

export interface ChatResult {
  answer: string
  citations: Array<{
    ref_id?: number
    document_id?: string
    document_name?: string
    title?: string
    url?: string
    source_type?: string
    page_number?: number
    page_label?: string
    chunk_index?: number
    snippet?: string
    full_text?: string
  }>
  model_used?: string
  engine?: string
  latency_seconds?: number
}

export async function queryChat(payload: {
  workspaceId: string
  query: string
  model?: string
  mode: AIMode
}): Promise<ChatResult> {
  return request<ChatResult>("/api/v1/chat/query", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      workspace_id: payload.workspaceId,
      query: payload.query,
      model: payload.model,
    }),
  })
}

export function mockChatAnswer(query: string, mode: AIMode): ChatResult {
  const lower = query.toLowerCase()
  if (lower.includes("chào") || lower.includes("hello") || lower.length < 8) {
    return {
      answer:
        "Xin chào, tôi là trợ lý Knowledge AI. Hãy hỏi về tài liệu trong workspace hiện tại — câu trả lời mẫu này **không** đến từ Local LLM.",
      citations: [],
      engine: "mock_chitchat",
      model_used: "mock",
    }
  }
  if (mode === "web") {
    return {
      answer:
        "Chế độ Web đang dùng **dữ liệu mô phỏng**. Không có kết quả tìm kiếm Internet thật cho đến khi backend Web Search được kết nối.\n\n[1]",
      citations: [
        {
          ref_id: 1,
          document_id: undefined,
          document_name: "example.org/hybrid-rag (mô phỏng)",
          page_number: undefined,
          snippet: "Đoạn web mẫu — không phải kết quả tìm kiếm thật.",
        },
      ],
      engine: "mock_web",
      model_used: "mock",
    }
  }
  return {
    answer: MOCK_ANSWER.content,
    citations: MOCK_ANSWER.citations.map((c) => ({
      ref_id: c.refId,
      document_id: c.documentId ?? undefined,
      document_name: c.documentName,
      page_number: c.pageNumber ?? undefined,
      chunk_index: c.chunkIndex ?? undefined,
      snippet: c.snippet,
    })),
    engine: "mock_local_rag",
    model_used: "mock",
  }
}

export function mapChatResult(result: ChatResult, mode: AIMode) {
  return {
    id: uid("msg"),
    role: "assistant" as const,
    content: result.answer,
    createdAt: nowIso(),
    citations: (result.citations ?? []).map((c, i) => {
      const rawName = c.document_name ?? c.title
      let docName = rawName
      const url = c.url ?? (c.document_id ? undefined : c.document_name?.startsWith("http") ? c.document_name : undefined)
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
        fullText: c.full_text ?? c.snippet ?? "",
        sourceKind: (c.document_id ? "local" : mode === "web" ? "web" : "local") as "local" | "web",
        url,
      }
    }),
    modeRequested: mode,
    modeUsed: mode === "auto" ? "local" : mode,
    engine: result.engine,
    latencySeconds: result.latency_seconds,
    fallbackReason: undefined as string | undefined,
  }
}
