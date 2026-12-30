import type {
  HardwareProfileMode,
  HardwareProfileSummary,
  SystemStatus,
} from "@/types"
import { authHeaders, clearSession } from "@/services/auth-service"

export const API_BASE = import.meta.env.VITE_API_BASE_URL ?? ""

export interface PaginatedResult<T> {
  items: T[]
  total: number
  limit: number
  offset: number
  hasMore: boolean
}

export async function authorizedFetch(path: string, init?: RequestInit): Promise<Response> {
  const headers = new Headers(init?.headers)
  Object.entries(authHeaders()).forEach(([key, value]) => headers.set(key, value))
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers })
  if (!res.ok) {
    if (res.status === 401) clearSession()
    const text = await res.text()
    let message = text || `HTTP ${res.status}`
    if (text) {
      try {
        const parsed = JSON.parse(text) as { detail?: unknown }
        if (parsed && typeof parsed.detail === "string" && parsed.detail.trim()) {
          message = parsed.detail.trim()
        }
      } catch {
        // Giữ nguyên nội dung text gốc nếu không phải JSON
      }
    }
    throw new Error(message)
  }
  return res
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await authorizedFetch(path, init)
  return res.json() as Promise<T>
}

function mapMemoryStatus(raw: unknown): HardwareProfileSummary["memoryStatus"] {
  if (!raw || typeof raw !== "object") return undefined
  const m = raw as Record<string, unknown>
  const pressureRaw = String(m.pressure ?? "moderate")
  const pressure: "low" | "moderate" | "abundant" =
    pressureRaw === "low" || pressureRaw === "abundant" ? pressureRaw : "moderate"
  return {
    totalRamGb: Number(m.total_ram_gb ?? 8),
    availableRamGb: Number(m.available_ram_gb ?? 4),
    usedRamGb: Number(m.used_ram_gb ?? 4),
    usedPercent: Number(m.used_percent ?? 50),
    lowRamThresholdGb: Number(m.low_ram_threshold_gb ?? 4.5),
    abundantRamThresholdGb: Number(m.abundant_ram_threshold_gb ?? 7.5),
    pressure,
    embeddingLoaded: Boolean(m.embedding_loaded),
    rerankerLoaded: Boolean(m.reranker_loaded),
    recommendedKeepAlive: String(m.recommended_keep_alive ?? "5m"),
    gpuName: m.gpu_name ? String(m.gpu_name) : null,
    gpuVramMb: Number(m.gpu_vram_mb ?? 0),
    autoEvictCount: Number(m.auto_evict_count ?? 0),
    lastEvictionReason: m.last_eviction_reason ? String(m.last_eviction_reason) : null,
    lastEvictionAt: m.last_eviction_at ? String(m.last_eviction_at) : null,
  }
}

function mapHardwareProfile(raw: Record<string, unknown> | undefined): HardwareProfileSummary | undefined {
  if (!raw) return undefined
  const specsRaw = (raw.specs ?? {}) as Record<string, unknown>
  const profilesRaw = Array.isArray(raw.profiles) ? (raw.profiles as Array<Record<string, unknown>>) : []
  return {
    activeId: (String(raw.active_id ?? "balanced") as HardwareProfileSummary["activeId"]),
    activeLabel: String(raw.active_label ?? "Cân bằng"),
    selectedMode: (String(raw.selected_mode ?? "auto") as HardwareProfileMode),
    recommendedId: (String(raw.recommended_id ?? "balanced") as HardwareProfileSummary["recommendedId"]),
    specs: {
      cpuCount: Number(specsRaw.cpu_count ?? 4),
      totalRamGb: Number(specsRaw.total_ram_gb ?? 8),
      availableRamGb: Number(specsRaw.available_ram_gb ?? 4),
      gpuName: specsRaw.gpu_name ? String(specsRaw.gpu_name) : null,
      gpuVramMb: Number(specsRaw.gpu_vram_mb ?? 0),
      hasDedicatedGpu: Boolean(specsRaw.has_dedicated_gpu),
    },
    memoryStatus: mapMemoryStatus(raw.memory_status),
    profiles: profilesRaw.map((p) => ({
      id: String(p.id ?? "balanced") as HardwareProfileSummary["activeId"],
      label: String(p.label ?? ""),
      description: String(p.description ?? ""),
      topK: Number(p.top_k ?? 4),
      numCtx: Number(p.num_ctx ?? 4096),
      rerankEnabled: Boolean(p.rerank_enabled),
      ftsFirstShortcut: Boolean(p.fts_first_shortcut),
      maxReasoningSteps: Number(p.max_reasoning_steps ?? 3),
      preferredModels: Array.isArray(p.preferred_models) ? p.preferred_models.map(String) : [],
    })),
  }
}

function mapStageLatency(raw?: Record<string, unknown>) {
  return {
    avgMs: Number(raw?.avg_ms ?? 0),
    p50Ms: Number(raw?.p50_ms ?? 0),
    p95Ms: Number(raw?.p95_ms ?? 0),
  }
}

export async function fetchSystemStatus(): Promise<SystemStatus> {
  const data = await request<{
    status: string
    ollama?: {
      running?: boolean
      available_models?: string[]
      vision_available?: boolean
      message?: string
    }
    hardware_profile?: Record<string, unknown>
    ai_queue?: Record<string, unknown>
    dense_retrieval?: Record<string, unknown>
    observability?: Record<string, unknown>
  }>("/api/v1/status")

  const rawObs = data.observability
  const rawLat = (rawObs?.latency ?? {}) as Record<string, Record<string, unknown>>
  const rawQc = (rawObs?.query_cache ?? {}) as Record<string, unknown>
  const rawQueue = data.ai_queue
  const rawDense = data.dense_retrieval

  return {
    backendOnline: true,
    ollamaRunning: Boolean(data.ollama?.running),
    ollamaModels: data.ollama?.available_models ?? [],
    visionAvailable: Boolean(data.ollama?.vision_available),
    internetOnline: navigator.onLine,
    usingMock: false,
    message: data.ollama?.message ?? "Backend đang phản hồi.",
    hardwareProfile: mapHardwareProfile(data.hardware_profile),
    aiQueue: rawQueue
      ? {
          maxConcurrency: Number(rawQueue.max_concurrency ?? 1),
          active: Number(rawQueue.active ?? 0),
          waiting: Number(rawQueue.waiting ?? 0),
        }
      : undefined,
    denseRetrieval: rawDense
      ? {
          enabled: Boolean(rawDense.enabled),
          model: String(rawDense.model ?? ""),
          activeBackend: String(rawDense.active_backend ?? rawDense.configured_backend ?? "sentence_transformers"),
          loaded: Boolean(rawDense.loaded),
          loading: Boolean(rawDense.loading),
          lastLoadSeconds: rawDense.last_load_seconds != null ? Number(rawDense.last_load_seconds) : null,
        }
      : undefined,
    observability: rawObs
      ? {
          totalTurns: Number(rawObs.total_turns ?? 0),
          recentSampleSize: Number(rawObs.recent_sample_size ?? 0),
          turnCacheHits: Number(rawObs.turn_cache_hits ?? 0),
          turnCacheHitRatePct: Number(rawObs.turn_cache_hit_rate_pct ?? 0),
          latency: {
            retrievalMs: mapStageLatency(rawLat.retrieval_ms),
            rerankMs: mapStageLatency(rawLat.rerank_ms),
            sandboxMs: mapStageLatency(rawLat.sandbox_ms),
            llmMs: mapStageLatency(rawLat.llm_ms),
            totalMs: mapStageLatency(rawLat.total_ms),
          },
          queryCache: {
            entries: Number(rawQc.entries ?? 0),
            maxEntries: Number(rawQc.max_entries ?? 128),
            ttlSeconds: Number(rawQc.ttl_seconds ?? 300),
            hits: Number(rawQc.hits ?? 0),
            misses: Number(rawQc.misses ?? 0),
            hitRatePct: Number(rawQc.hit_rate_pct ?? 0),
          },
        }
      : undefined,
  }
}

export async function updateHardwareProfileApi(mode: HardwareProfileMode): Promise<{
  hardwareProfile?: HardwareProfileSummary
  message: string
}> {
  const data = await request<{
    hardware_profile?: Record<string, unknown>
    message?: string
  }>("/api/v1/system/hardware-profile", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode }),
  })
  return {
    hardwareProfile: mapHardwareProfile(data.hardware_profile),
    message: String(data.message ?? "Đã cập nhật hồ sơ hiệu năng."),
  }
}

export async function freeSystemMemoryApi(): Promise<{
  hardwareProfile?: HardwareProfileSummary
  unloadedOllamaModels: string[]
  message: string
}> {
  const data = await request<{
    hardware_profile?: Record<string, unknown>
    unloaded_ollama_models?: string[]
    message?: string
  }>("/api/v1/system/free-memory", {
    method: "POST",
  })
  return {
    hardwareProfile: mapHardwareProfile(data.hardware_profile),
    unloadedOllamaModels: Array.isArray(data.unloaded_ollama_models)
      ? data.unloaded_ollama_models.map(String)
      : [],
    message: String(data.message ?? "Đã giải phóng bộ nhớ các model AI."),
  }
}

// ==========================================
// BYOK Cloud API Configuration
// ==========================================

export type CloudByokProvider = "gemini" | "openai"

export interface CloudByokConfig {
  provider: CloudByokProvider
  model: string
  base_url: string
  enabled: boolean
  has_api_key: boolean
  masked_api_key: string
}

export interface CloudByokConfigUpdate {
  provider: CloudByokProvider
  model: string
  api_key?: string | null
  base_url?: string | null
  enabled: boolean
}

export async function fetchCloudConfigApi(): Promise<CloudByokConfig> {
  return request<CloudByokConfig>("/api/v1/system/cloud-config")
}

export async function updateCloudConfigApi(
  payload: CloudByokConfigUpdate,
): Promise<CloudByokConfig> {
  return request<CloudByokConfig>("/api/v1/system/cloud-config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
}
