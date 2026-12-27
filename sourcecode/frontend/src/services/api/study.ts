import { authorizedFetch, request } from "./client"

export interface StudySummaryPayload {
  workspace_id: string
  document_id?: string | null
  document_ids?: string[] | null
  focus_prompt?: string
  model?: string
}

export interface StudySummaryResponse {
  title: string
  markdown: string
  is_mock: boolean
  error?: string
}

export async function fetchAiSummaryApi(
  payload: StudySummaryPayload,
  signal?: AbortSignal,
): Promise<StudySummaryResponse> {
  return request<StudySummaryResponse>("/api/v1/study/summary", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  })
}

export async function streamAiSummaryApi(
  payload: StudySummaryPayload,
  onProgress?: (partialMarkdown: string, title: string) => void,
  signal?: AbortSignal,
): Promise<StudySummaryResponse> {
  const res = await authorizedFetch("/api/v1/study/summary/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  })

  if (!res.body) {
    return fetchAiSummaryApi(payload, signal)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder("utf-8")
  let buffer = ""
  let title = "Tóm tắt AI"
  let markdown = ""
  let isMock = false
  let errorMsg: string | undefined

  const processLine = (rawLine: string) => {
    const line = rawLine.trim()
    if (!line || line.startsWith(":") || !line.startsWith("data:")) return
    const jsonStr = line.slice(5).trim()
    if (!jsonStr || jsonStr === "[DONE]") return
    try {
      const evt = JSON.parse(jsonStr) as {
        type?: string
        title?: string
        content?: string
        markdown?: string
        error?: string
        is_mock?: boolean
      }
      if (evt.title) title = evt.title
      if (typeof evt.is_mock === "boolean") isMock = evt.is_mock
      if (evt.type === "token" && evt.content) {
        markdown += evt.content
        onProgress?.(markdown, title)
      } else if (evt.type === "done") {
        if (typeof evt.markdown === "string") {
          markdown = evt.markdown
        }
        onProgress?.(markdown, title)
      } else if (evt.type === "error") {
        errorMsg = evt.error || "Quá trình sinh tóm tắt gặp lỗi."
        isMock = true
      }
    } catch {
      // Bỏ qua dòng SSE không hợp lệ
    }
  }

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split("\n")
      buffer = lines.pop() ?? ""

      for (const rawLine of lines) {
        processLine(rawLine)
      }
    }
    buffer += decoder.decode()
    if (buffer.trim()) {
      for (const tailLine of buffer.split("\n")) {
        processLine(tailLine)
      }
    }
  } finally {
    reader.releaseLock()
  }

  return {
    title,
    markdown: markdown.trim(),
    is_mock: isMock,
    error: errorMsg,
  }
}

export interface StudyQuizPayload {
  workspace_id: string
  document_id?: string | null
  document_ids?: string[] | null
  difficulty?: "easy" | "medium" | "hard"
  question_count?: number
  focus_prompt?: string | null
  model?: string
}

export interface StudyQuizCitationPayload {
  documentId?: string | null
  documentName: string
  pageNumber?: number | null
  chunkIndex?: number | null
  snippet?: string
}

export interface StudyQuizResponse {
  title: string
  difficulty: "easy" | "medium" | "hard"
  questions: Array<{
    id: string
    prompt: string
    options: string[]
    answerIndex: number
    explanation: string
    citation?: StudyQuizCitationPayload | null
  }>
  is_mock: boolean
  error?: string
}

export async function fetchAiQuizApi(
  payload: StudyQuizPayload,
  signal?: AbortSignal,
): Promise<StudyQuizResponse> {
  return request<StudyQuizResponse>("/api/v1/study/quiz", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  })
}

export type FlashcardStyleApi = "term_definition" | "qa" | "vocabulary" | "cloze"

export interface StudyFlashcardsPayload {
  workspace_id: string
  document_id?: string | null
  document_ids?: string[] | null
  count?: number
  card_style?: FlashcardStyleApi
  focus_prompt?: string | null
  model?: string
}

export interface StudyFlashcardsResponse {
  title?: string
  card_style?: FlashcardStyleApi
  flashcards: Array<{
    id: string
    front: string
    back: string
    example?: string
    cardStyle?: FlashcardStyleApi
    citation?: StudyQuizCitationPayload | null
    status: "new" | "remembered" | "review"
    is_mock: boolean
  }>
  is_mock: boolean
  error?: string
}

export async function fetchAiFlashcardsApi(
  payload: StudyFlashcardsPayload,
  signal?: AbortSignal,
): Promise<StudyFlashcardsResponse> {
  return request<StudyFlashcardsResponse>("/api/v1/study/flashcards", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  })
}

export interface StudyMindmapNodePayload {
  id?: string
  label: string
  detail?: string
  children?: StudyMindmapNodePayload[]
}

export interface StudyMindmapPayload {
  workspace_id: string
  document_id?: string | null
  document_ids?: string[] | null
  focus_prompt?: string
  max_depth?: number
  model?: string
}

export interface StudyMindmapResponse {
  root: StudyMindmapNodePayload | null
  is_mock: boolean
  error?: string
}

export async function fetchAiMindmapApi(
  payload: StudyMindmapPayload,
  signal?: AbortSignal,
): Promise<StudyMindmapResponse> {
  return request<StudyMindmapResponse>("/api/v1/study/mindmap", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  })
}

export interface StudyNotesPayload {
  workspace_id: string
  document_id?: string | null
  document_ids?: string[] | null
  focus_prompt?: string
  model?: string
}

export interface StudyNotesResponse {
  title: string
  markdown: string
  is_mock: boolean
  error?: string
}

export async function fetchAiNotesApi(
  payload: StudyNotesPayload,
  signal?: AbortSignal,
): Promise<StudyNotesResponse> {
  return request<StudyNotesResponse>("/api/v1/study/notes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  })
}

export interface StudyPlanPayload {
  workspace_id: string
  document_id?: string | null
  document_ids?: string[] | null
  start_date?: string
  day_span?: number
  focus_prompt?: string | null
  model?: string
}

export interface StudyPlanTaskResponse {
  title: string
  due_date: string
  detail?: string
}

export interface StudyPlanResponse {
  tasks: StudyPlanTaskResponse[]
  is_mock: boolean
  error?: string
}

export async function fetchAiPlanApi(
  payload: StudyPlanPayload,
  signal?: AbortSignal,
): Promise<StudyPlanResponse> {
  return request<StudyPlanResponse>("/api/v1/study/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  })
}

export interface StudyArtifactRecord {
  id: string
  workspace_id: string
  document_id?: string | null
  artifact_type: string
  title: string
  data: any
  created_at?: string
}

export async function fetchStudyArtifactsApi(
  workspaceId: string,
  artifactType?: string,
  optionsOrSignal?: AbortSignal | { limit?: number; offset?: number; signal?: AbortSignal },
): Promise<{
  artifacts: StudyArtifactRecord[]
  total?: number
  limit?: number
  offset?: number
  has_more?: boolean
}> {
  const isSignal =
    optionsOrSignal != null &&
    ((typeof AbortSignal !== "undefined" && optionsOrSignal instanceof AbortSignal) ||
      "aborted" in optionsOrSignal)
  const options = isSignal
    ? { signal: optionsOrSignal as AbortSignal }
    : (optionsOrSignal as { limit?: number; offset?: number; signal?: AbortSignal } | undefined)

  const params = new URLSearchParams()
  if (artifactType) params.set("artifact_type", artifactType)
  if (options?.limit != null) params.set("limit", String(options.limit))
  if (options?.offset != null) params.set("offset", String(options.offset))
  const qs = params.toString() ? `?${params.toString()}` : ""
  return request<{
    artifacts: StudyArtifactRecord[]
    total?: number
    limit?: number
    offset?: number
    has_more?: boolean
  }>(`/api/v1/workspaces/${workspaceId}/study-artifacts${qs}`, {
    signal: options?.signal,
  })
}

export async function saveStudyArtifactApi(
  workspaceId: string,
  payload: { document_id?: string | null; artifact_type: string; title: string; data: any },
): Promise<{ artifact: StudyArtifactRecord }> {
  return request<{ artifact: StudyArtifactRecord }>(`/api/v1/workspaces/${workspaceId}/study-artifacts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
}

export async function updateStudyArtifactApi(
  workspaceId: string,
  artifactId: string,
  payload: { title?: string; data?: any },
): Promise<{ artifact: StudyArtifactRecord }> {
  return request<{ artifact: StudyArtifactRecord }>(
    `/api/v1/workspaces/${workspaceId}/study-artifacts/${artifactId}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  )
}

export async function deleteStudyArtifactApi(
  workspaceId: string,
  artifactId: string,
): Promise<{ message: string; id: string }> {
  return request<{ message: string; id: string }>(`/api/v1/workspaces/${workspaceId}/study-artifacts/${artifactId}`, {
    method: "DELETE",
  })
}

export type ExportDocumentFormat = "md" | "docx" | "pdf"

export async function exportStudyDocumentApi(payload: {
  title: string
  content: string
  format: ExportDocumentFormat
}): Promise<Blob> {
  const res = await authorizedFetch("/api/v1/study/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
  return res.blob()
}
