import type { KnowledgeDocument, SearchHit, Workspace } from "@/types"
import { authHeaders, clearSession } from "@/services/auth-service"
import { fileKindFromName, nowIso } from "@/utils/format"
import { API_BASE, request, type PaginatedResult } from "./client"

export function mapBackendWorkspace(w: Record<string, unknown>): Workspace {
  const createdAt = String(w.created_at ?? nowIso())
  const updatedAt = String(w.updated_at ?? createdAt)
  return {
    id: String(w.id),
    name: String(w.name ?? "Workspace mới"),
    description: String(w.description ?? ""),
    category: w.category ? String(w.category) : "Chung",
    icon: w.icon ? String(w.icon) : "folder",
    docCount: w.doc_count != null ? Number(w.doc_count) : undefined,
    conversationCount: w.conversation_count != null ? Number(w.conversation_count) : undefined,
    createdAt,
    updatedAt,
  }
}

export async function fetchWorkspaces(): Promise<Workspace[]> {
  const data = await request<{ workspaces: Array<Record<string, unknown>> }>("/api/v1/workspaces")
  return (data.workspaces ?? []).map(mapBackendWorkspace)
}

export async function createWorkspaceApi(
  name = "",
  description = "",
  category = "Chung",
): Promise<Workspace> {
  const data = await request<{ workspace: Record<string, unknown> }>(
    "/api/v1/workspaces",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, description, category }),
    },
  )
  return mapBackendWorkspace(data.workspace)
}

export async function updateWorkspaceApi(
  workspaceId: string,
  name: string,
  description = "",
  category?: string,
) {
  const body: Record<string, string> = { name, description }
  if (category !== undefined) body.category = category
  const data = await request<{ workspace: Record<string, unknown> }>(
    `/api/v1/workspaces/${workspaceId}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
  )
  return { workspace: mapBackendWorkspace(data.workspace) }
}

export async function deleteWorkspaceApi(workspaceId: string) {
  return request<{ message: string }>(`/api/v1/workspaces/${workspaceId}`, { method: "DELETE" })
}

export async function generateWorkspaceMetadataApi(workspaceId: string): Promise<{
  updated: boolean
  source: string
  workspace: Workspace | null
}> {
  const data = await request<{
    updated: boolean
    source: string
    workspace?: Record<string, unknown> | null
  }>(`/api/v1/workspaces/${workspaceId}/generate-metadata`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  })
  return {
    updated: Boolean(data.updated),
    source: String(data.source ?? "ai"),
    workspace: data.workspace ? mapBackendWorkspace(data.workspace) : null,
  }
}

export async function searchWorkspacesSemanticApi(
  query: string,
  signal?: AbortSignal,
): Promise<{ workspaces: Workspace[]; searchMode: string }> {
  const params = new URLSearchParams({ q: query })
  const data = await request<{ workspaces: Array<Record<string, unknown>>; search_mode?: string }>(
    `/api/v1/workspaces/search?${params.toString()}`,
    { signal },
  )
  return {
    workspaces: (data.workspaces ?? []).map(mapBackendWorkspace),
    searchMode: String(data.search_mode ?? "semantic"),
  }
}

export async function searchGlobalSemanticApi(
  query: string,
  kind = "all",
  signal?: AbortSignal,
): Promise<{ hits: SearchHit[]; searchMode: string }> {
  const params = new URLSearchParams({ q: query, kind })
  const data = await request<{ hits: SearchHit[]; search_mode?: string }>(
    `/api/v1/search?${params.toString()}`,
    { signal },
  )
  return {
    hits: data.hits ?? [],
    searchMode: String(data.search_mode ?? "semantic"),
  }
}

function mapBackendDocument(
  d: Record<string, unknown>,
  workspaceId: string,
): KnowledgeDocument {
  const name = String(d.file_name ?? "document")
  const fileType = fileKindFromName(name)
  const statusRaw = String(d.status ?? "ready")
  const status =
    statusRaw === "ready" || statusRaw === "indexed" || statusRaw === "completed"
      ? "ready"
      : statusRaw === "failed" || statusRaw === "error"
        ? "failed"
        : "uploaded"
  return {
    id: String(d.id),
    workspaceId: String(d.workspace_id ?? workspaceId),
    notebookId: d.notebook_id ? String(d.notebook_id) : null,
    fileName: name,
    fileType,
    fileSize: Number(d.file_size ?? 0),
    status,
    createdAt: String(d.created_at ?? nowIso()),
    totalChunks: Number(d.total_chunks ?? 0),
    pageCount:
      Number(d.total_pages ?? 0) > 0
        ? Number(d.total_pages)
        : Number(d.total_chunks ?? 0) > 0
          ? Math.max(1, Math.ceil(Number(d.total_chunks) / 4))
          : 0,
    extractedText: "",
    versionGroupId: d.version_group_id ? String(d.version_group_id) : undefined,
    versionNumber: d.version_number != null ? Number(d.version_number) : 1,
    isLatest: d.is_latest != null ? Boolean(d.is_latest) : true,
    supersededBy: d.superseded_by ? String(d.superseded_by) : null,
    effectiveDate: d.effective_date ? String(d.effective_date) : null,
    mock: false,
  } satisfies KnowledgeDocument
}

export async function fetchDocumentsPage(
  workspaceId: string,
  options?: { limit?: number; offset?: number; signal?: AbortSignal },
): Promise<PaginatedResult<KnowledgeDocument>> {
  const params = new URLSearchParams()
  if (options?.limit != null) params.set("limit", String(options.limit))
  if (options?.offset != null) params.set("offset", String(options.offset))
  const qs = params.toString() ? `?${params.toString()}` : ""
  const data = await request<{
    documents: Array<Record<string, unknown>>
    total?: number
    limit?: number
    offset?: number
    has_more?: boolean
  }>(`/api/v1/workspaces/${workspaceId}/documents${qs}`, {
    signal: options?.signal,
  })
  const items = (data.documents ?? []).map((d) => mapBackendDocument(d, workspaceId))
  const offset = Number(data.offset ?? options?.offset ?? 0)
  const total = Number(data.total ?? offset + items.length)
  const limit = Number(data.limit ?? options?.limit ?? Math.max(items.length, 50))
  const hasMore = data.has_more != null ? Boolean(data.has_more) : offset + items.length < total
  return { items, total, limit, offset, hasMore }
}

export async function fetchDocuments(
  workspaceId: string,
  signal?: AbortSignal,
): Promise<KnowledgeDocument[]> {
  const page = await fetchDocumentsPage(workspaceId, { limit: 100, offset: 0, signal })
  return page.items
}

export async function diffWorkspaceDocumentsApi(
  workspaceId: string,
  payload: { oldDocumentId?: string | null; newDocumentId?: string | null; includeAiSummary?: boolean },
): Promise<{
  ok: boolean
  similarity_percent: number
  total_changes: number
  changes: Array<{ kind: string; before: string; after: string }>
  markdown: string
  old_document: Record<string, unknown>
  new_document: Record<string, unknown>
}> {
  return request(`/api/v1/workspaces/${workspaceId}/documents/diff`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      old_document_id: payload.oldDocumentId ?? undefined,
      new_document_id: payload.newDocumentId ?? undefined,
      include_ai_summary: payload.includeAiSummary ?? true,
    }),
  })
}

export async function uploadDocument(workspaceId: string, file: File) {
  const form = new FormData()
  form.append("file", file)
  return request<{ message: string; document?: Record<string, unknown> }>(
    `/api/v1/workspaces/${workspaceId}/documents/upload`,
    { method: "POST", body: form },
  )
}

export function uploadDocumentWithProgress(
  workspaceId: string,
  file: File,
  options?: {
    notebookId?: string | null
    deferMetadata?: boolean
    replaceDocumentId?: string | null
    effectiveDate?: string | null
    autoVersion?: boolean
    onProgress?: (percent: number) => void
    signal?: AbortSignal
  },
): Promise<{
  message: string
  document?: Record<string, unknown>
  workspace?: Record<string, unknown> | null
  metadata_source?: string
  warnings?: string[]
}> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open("POST", `${API_BASE}/api/v1/workspaces/${workspaceId}/documents/upload`)
    Object.entries(authHeaders()).forEach(([key, value]) => xhr.setRequestHeader(key, value))

    let settled = false
    const onAbort = () => {
      if (settled) return
      settled = true
      cleanup()
      xhr.abort()
      reject(new DOMException("Đã hủy tải lên.", "AbortError"))
    }
    const cleanup = () => {
      options?.signal?.removeEventListener("abort", onAbort)
    }

    if (options?.signal) {
      if (options.signal.aborted) {
        reject(new DOMException("Đã hủy tải lên.", "AbortError"))
        return
      }
      options.signal.addEventListener("abort", onAbort, { once: true })
    }

    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && options?.onProgress && !options?.signal?.aborted) {
        const pct = Math.min(100, Math.round((ev.loaded / ev.total) * 100))
        options.onProgress(pct)
      }
    }

    xhr.onload = () => {
      if (settled) return
      settled = true
      cleanup()
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText))
        } catch {
          resolve({ message: "OK" })
        }
      } else {
        if (xhr.status === 401) {
          clearSession()
        }
        reject(new Error(xhr.responseText || `HTTP ${xhr.status}`))
      }
    }

    xhr.onerror = () => {
      if (settled) return
      settled = true
      cleanup()
      reject(new Error("Lỗi kết nối mạng khi tải tệp lên."))
    }

    xhr.onabort = () => {
      if (settled) return
      settled = true
      cleanup()
      reject(new DOMException("Đã hủy tải lên.", "AbortError"))
    }

    const form = new FormData()
    form.append("file", file)
    if (options?.notebookId) {
      form.append("notebook_id", options.notebookId)
    }
    if (options?.deferMetadata) {
      form.append("defer_metadata", "true")
    }
    if (options?.replaceDocumentId) {
      form.append("replace_document_id", options.replaceDocumentId)
    }
    if (options?.effectiveDate) {
      form.append("effective_date", options.effectiveDate)
    }
    if (options?.autoVersion) {
      form.append("auto_version", "true")
    }
    xhr.send(form)
  })
}

export async function updateDocumentApi(
  documentId: string,
  payload: { fileName?: string; workspaceId?: string; notebookId?: string | null },
) {
  const body: Record<string, unknown> = {}
  if (payload.fileName !== undefined) body.file_name = payload.fileName
  if (payload.workspaceId !== undefined) body.workspace_id = payload.workspaceId
  if (payload.notebookId !== undefined) body.notebook_id = payload.notebookId
  return request<{ message: string; document?: Record<string, unknown> }>(
    `/api/v1/documents/${documentId}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
  )
}

export async function deleteDocumentApi(documentId: string) {
  return request<{ message: string }>(`/api/v1/documents/${documentId}`, { method: "DELETE" })
}

export interface DocumentChunkRecord {
  id: string
  document_id: string
  workspace_id: string
  chunk_index: number
  page_number: number
  token_count: number
  content: string
  created_at?: string
}

export interface DocumentChunksApiResponse {
  document: {
    id: string
    workspace_id: string
    workspace_name?: string
    file_name: string
    file_type: string
    file_size: number
    total_pages: number
    total_chunks: number
    status: string
    created_at: string
  }
  chunks: DocumentChunkRecord[]
  total: number
  total_chunks: number
}

export async function fetchDocumentChunks(
  documentId: string,
  page?: number,
  signal?: AbortSignal,
): Promise<DocumentChunksApiResponse> {
  const url = page != null && page > 0
    ? `/api/v1/documents/${documentId}/chunks?page=${page}`
    : `/api/v1/documents/${documentId}/chunks`
  return request<DocumentChunksApiResponse>(url, { signal })
}

export async function fetchAllDocumentChunks(
  documentId: string,
  signal?: AbortSignal,
): Promise<DocumentChunksApiResponse> {
  const base = `/api/v1/documents/${documentId}/chunks`
  const first = await request<DocumentChunksApiResponse>(`${base}?limit=200&offset=0`, { signal })
  const chunks = [...first.chunks]
  while (chunks.length < first.total_chunks) {
    const next = await request<DocumentChunksApiResponse>(
      `${base}?limit=200&offset=${chunks.length}`,
      { signal },
    )
    if (next.chunks.length === 0) break
    chunks.push(...next.chunks)
  }
  return { ...first, chunks, total: chunks.length }
}

export async function fetchDocumentDetail(
  documentId: string,
): Promise<{ document: DocumentChunksApiResponse["document"] }> {
  return request<{ document: DocumentChunksApiResponse["document"] }>(`/api/v1/documents/${documentId}`)
}

export interface DocumentGuideResponse {
  document_id: string
  file_name: string
  file_type: string
  total_pages: number
  total_chunks: number
  doc_category: string
  has_legacy_pua?: boolean
  summary: string
  outline: string[]
  suggested_questions: string[]
}

export async function fetchDocumentGuideApi(documentId: string): Promise<DocumentGuideResponse> {
  return request<DocumentGuideResponse>(`/api/v1/documents/${documentId}/guide`)
}

export async function rebuildDocumentApi(documentId: string): Promise<{
  document_id: string
  file_name: string
  total_pages: number
  total_chunks: number
  rebuilt: boolean
}> {
  return request(`/api/v1/documents/${documentId}/rebuild`, {
    method: "POST",
  })
}

export async function saveWorkspaceNoteApi(
  workspaceId: string,
  payload: {
    title: string
    content: string
    notebook_id?: string | null
    document_id?: string | null
  },
): Promise<{ note: Record<string, unknown> }> {
  return request<{ note: Record<string, unknown> }>(`/api/v1/workspaces/${workspaceId}/notes`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
}
