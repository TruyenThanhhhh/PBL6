import { useEffect, useMemo, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import {
  ArrowUpRight,
  ArrowUpDown,
  BookOpen,
  Brain,
  Check,
  Clock,
  Compass,
  Cpu,
  Database,
  FileText,
  Filter,
  FolderKanban,
  GraduationCap,
  Layers,
  LayoutGrid,
  Loader2,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  Plus,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react"
import { ConfirmDialog, NameDialog } from "@/components/common/NameDialog"
import { PebbleBrandMark, PebbleMascot } from "@/components/common/PebbleMascot"
import { OllamaStatusPill, UserProfileMenu } from "@/components/layout/HeaderControls"
import {
  DropdownMenu,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
} from "@/components/ui"
import { useSystemStatus } from "@/hooks/useSystemStatus"
import { useAuthSession } from "@/hooks/useAuthSession"
import {
  deleteWorkspaceApi,
  generateWorkspaceMetadataApi,
  searchWorkspacesSemanticApi,
  updateWorkspaceApi,
} from "@/services/api"
import { useAppStore } from "@/store/app-store"
import { formatBytes, greeting, relativeTime } from "@/utils/format"
import { createQuickWorkspaceFlow, hasDuplicateName } from "@/features/workspaces/workspace-utils"
import type { Workspace } from "@/types"
import { cn } from "@/utils/cn"

type SortOption = "newest" | "oldest" | "name-asc" | "name-desc" | "documents"
type DocFilterOption = "all" | "has-docs" | "empty"

const SORT_LABELS: Record<SortOption, string> = {
  newest: "Mới nhất",
  oldest: "Cũ nhất",
  "name-asc": "Tên A–Z",
  "name-desc": "Tên Z–A",
  documents: "Nhiều tài liệu",
}

const DOC_FILTER_LABELS: Record<DocFilterOption, string> = {
  all: "Tất cả",
  "has-docs": "Có tài liệu",
  empty: "Chưa có tài liệu",
}

interface WorkspaceAccent {
  emblemBg: string
  emblemText: string
  emblemBorder: string
  emblemHover: string
  accentLine: string
  dot: string
  hoverGlow: string
}

const WORKSPACE_ACCENTS: WorkspaceAccent[] = [
  {
    // Warm Terracotta (Brand core)
    emblemBg: "bg-[#FDF1E8] dark:bg-bg-secondary",
    emblemText: "text-[#C8754B] dark:text-[#E89B72]",
    emblemBorder: "border-[#F1D8C5] dark:border-line",
    emblemHover: "group-hover:border-[#C8754B] group-hover:bg-[#C8754B] group-hover:text-white",
    accentLine: "bg-[#C8754B]",
    dot: "bg-[#C8754B]",
    hoverGlow: "group-hover:border-[#DFC2AE] dark:group-hover:border-brand/50",
  },
  {
    // Warm Honey Amber
    emblemBg: "bg-[#FCF4E3] dark:bg-bg-secondary",
    emblemText: "text-[#B6781E] dark:text-[#E8B058]",
    emblemBorder: "border-[#EFE0BC] dark:border-line",
    emblemHover: "group-hover:border-[#C98A2B] group-hover:bg-[#C98A2B] group-hover:text-white",
    accentLine: "bg-[#D19333]",
    dot: "bg-[#D19333]",
    hoverGlow: "group-hover:border-[#E6D0A3] dark:group-hover:border-warning/50",
  },
  {
    // Muted Earthy Sage
    emblemBg: "bg-[#EEF6F1] dark:bg-bg-secondary",
    emblemText: "text-[#357A58] dark:text-[#5BBF8A]",
    emblemBorder: "border-[#CEE3D7] dark:border-line",
    emblemHover: "group-hover:border-[#3D8863] group-hover:bg-[#3D8863] group-hover:text-white",
    accentLine: "bg-[#4A9470]",
    dot: "bg-[#4A9470]",
    hoverGlow: "group-hover:border-[#BDD8C9] dark:group-hover:border-success/50",
  },
  {
    // Dusty Slate Sky
    emblemBg: "bg-[#EFF4FA] dark:bg-bg-secondary",
    emblemText: "text-[#3D6A99] dark:text-[#7EB0E0]",
    emblemBorder: "border-[#D0DFF0] dark:border-line",
    emblemHover: "group-hover:border-[#4978AA] group-hover:bg-[#4978AA] group-hover:text-white",
    accentLine: "bg-[#5584B5]",
    dot: "bg-[#5584B5]",
    hoverGlow: "group-hover:border-[#C0D3E8] dark:group-hover:border-[#7EB0E0]/45",
  },
  {
    // Soft Clay Plum
    emblemBg: "bg-[#F6F0F9] dark:bg-bg-secondary",
    emblemText: "text-[#7A5494] dark:text-[#C19CD9]",
    emblemBorder: "border-[#E3D3EC] dark:border-line",
    emblemHover: "group-hover:border-[#855FA0] group-hover:bg-[#855FA0] group-hover:text-white",
    accentLine: "bg-[#906BAA]",
    dot: "bg-[#906BAA]",
    hoverGlow: "group-hover:border-[#D6C2E3] dark:group-hover:border-[#C19CD9]/45",
  },
]

function getWorkspaceAccent(category: string | undefined, index: number): WorkspaceAccent {
  switch (category) {
    case "Nghiên cứu":
      return WORKSPACE_ACCENTS[0]
    case "Ngoại ngữ":
      return WORKSPACE_ACCENTS[1]
    case "Đại học":
      return WORKSPACE_ACCENTS[2]
    case "Kỹ thuật":
      return WORKSPACE_ACCENTS[3]
    case "Dự án":
      return WORKSPACE_ACCENTS[4]
    default:
      return WORKSPACE_ACCENTS[index % WORKSPACE_ACCENTS.length]
  }
}

/**
 * AI Knowledge Workspace emblem — avoids traditional folder look.
 */
function AIWorkspaceEmblem({ category, index }: { category?: string; index: number }) {
  switch (category) {
    case "Kỹ thuật":
      return <Cpu className="h-4.5 w-4.5" />
    case "Nghiên cứu":
      return <Compass className="h-4.5 w-4.5" />
    case "Ngoại ngữ":
      return <BookOpen className="h-4.5 w-4.5" />
    case "Đại học":
      return <GraduationCap className="h-4.5 w-4.5" />
    default: {
      const icons = [Sparkles, Brain, Layers, BookOpen]
      const Icon = icons[index % icons.length]
      return <Icon className="h-4.5 w-4.5" />
    }
  }
}

export function WorkspaceHubPage() {
  const navigate = useNavigate()
  const searchInputRef = useRef<HTMLInputElement>(null)
  useSystemStatus()
  const { user, authenticated } = useAuthSession()

  const workspaces = useAppStore((s) => s.workspaces)
  const documents = useAppStore((s) => s.documents)
  const conversations = useAppStore((s) => s.conversations)
  const setCurrent = useAppStore((s) => s.setCurrentWorkspace)
  const updateWorkspace = useAppStore((s) => s.updateWorkspace)
  const mergeWorkspaces = useAppStore((s) => s.mergeWorkspacesFromBackend)
  const deleteWorkspace = useAppStore((s) => s.deleteWorkspace)
  const createConversation = useAppStore((s) => s.createConversation)
  const status = useAppStore((s) => s.status)
  const toast = useAppStore((s) => s.toast)

  // Search, Filter & Sort state
  const [searchQuery, setSearchQuery] = useState("")
  const [docFilter, setDocFilter] = useState<DocFilterOption>("all")
  const [sortOption, setSortOption] = useState<SortOption>("newest")
  const [semanticResults, setSemanticResults] = useState<Workspace[] | null>(null)
  const [searchingSemantic, setSearchingSemantic] = useState(false)

  // Quick Create & Dialogs
  const [creatingWs, setCreatingWs] = useState(false)
  const [editTarget, setEditTarget] = useState<Workspace | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Workspace | null>(null)

  useEffect(() => {
    const q = searchQuery.trim()
    if (!q || !authenticated || !status.backendOnline) {
      return
    }

    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      setSearchingSemantic(true)
      try {
        const res = await searchWorkspacesSemanticApi(q, controller.signal)
        if (!controller.signal.aborted) {
          setSemanticResults(res.workspaces)
        }
      } catch {
        if (!controller.signal.aborted) {
          setSemanticResults(null)
        }
      } finally {
        if (!controller.signal.aborted) {
          setSearchingSemantic(false)
        }
      }
    }, 280)

    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [searchQuery, authenticated, status.backendOnline])

  const activeSemanticResults =
    searchQuery.trim() && authenticated && status.backendOnline ? semanticResults : null
  const showSearchingSemantic =
    Boolean(searchQuery.trim() && authenticated && status.backendOnline && searchingSemantic)

  // Compact Metrics (3 key stats)
  const totalDocs = useMemo(() => {
    const backendSum = workspaces.reduce((acc, w) => acc + (w.docCount ?? 0), 0)
    const hasBackendCounts = workspaces.some((w) => w.docCount !== undefined)
    return hasBackendCounts ? backendSum : documents.length
  }, [workspaces, documents.length])

  const totalSizeBytes = useMemo(
    () => documents.reduce((acc, d) => acc + (d.fileSize || 0), 0),
    [documents],
  )
  const totalSizeDisplay = formatBytes(totalSizeBytes)

  const hasActiveFilters = Boolean(searchQuery.trim()) || docFilter !== "all"

  const resetAllFilters = () => {
    setSearchQuery("")
    setDocFilter("all")
    setSemanticResults(null)
    setSearchingSemantic(false)
    searchInputRef.current?.focus()
  }

  // Filtered and Sorted Workspaces
  const filteredWorkspaces = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    const baseList =
      q && activeSemanticResults !== null
        ? activeSemanticResults
        : workspaces.filter((w) => {
            if (!q) return true
            const matchName = w.name.toLowerCase().includes(q)
            const matchDesc = (w.description || "").toLowerCase().includes(q)
            return matchName || matchDesc
          })

    const filtered = baseList.filter((w) => {
      if (docFilter !== "all") {
        const count = w.docCount ?? documents.filter((d) => d.workspaceId === w.id).length
        if (docFilter === "has-docs" && count === 0) return false
        if (docFilter === "empty" && count > 0) return false
      }
      return true
    })

    if (q && activeSemanticResults !== null && sortOption === "newest") {
      return filtered
    }

    return [...filtered].sort((a, b) => {
      switch (sortOption) {
        case "name-asc":
          return a.name.localeCompare(b.name, "vi")
        case "name-desc":
          return b.name.localeCompare(a.name, "vi")
        case "oldest":
          return a.updatedAt.localeCompare(b.updatedAt)
        case "documents": {
          const aDocs = a.docCount ?? documents.filter((d) => d.workspaceId === a.id).length
          const bDocs = b.docCount ?? documents.filter((d) => d.workspaceId === b.id).length
          return bDocs - aDocs
        }
        default:
          return b.updatedAt.localeCompare(a.updatedAt)
      }
    })
  }, [workspaces, searchQuery, activeSemanticResults, docFilter, sortOption, documents])

  // Actions: Enter Workspace Studio
  const handleEnterWorkspace = (w: Workspace, forceNewChat = false, silent = false) => {
    setCurrent(w.id)
    if (!silent) {
      toast({
        title: "Đã mở Workspace Studio",
        description: w.name,
        tone: "info",
      })
    }
    const convInWs = conversations.find((c) => c.workspaceId === w.id)
    if (convInWs && !forceNewChat) {
      navigate(`/chat/${convInWs.id}`)
    } else if (forceNewChat && !convInWs) {
      const newConv = createConversation(w.id)
      navigate(`/chat/${newConv.id}`)
    } else {
      navigate("/chat")
    }
  }

  const handleQuickCreateWorkspace = async () => {
    if (creatingWs) return
    setCreatingWs(true)
    try {
      const ws = await createQuickWorkspaceFlow(authenticated)
      handleEnterWorkspace(ws, false, true)
    } catch (err) {
      toast({
        title: "Không thể tạo Workspace",
        description: err instanceof Error ? err.message : "Lỗi kết nối backend",
        tone: "error",
      })
    } finally {
      setCreatingWs(false)
    }
  }

  const validateWorkspaceName = (exceptId?: string) => (name: string) =>
    hasDuplicateName(
      workspaces.filter((w) => w.id !== exceptId).map((w) => w.name),
      name,
    )
      ? "Đã có không gian cùng tên."
      : null

  const statItems = [
    { label: "Workspace", value: String(workspaces.length), icon: LayoutGrid },
    { label: "Tài liệu", value: String(totalDocs), icon: FileText },
    { label: "Dung lượng", value: totalSizeDisplay, icon: Database },
  ]

  return (
    <div className="flex min-h-screen flex-col bg-bg-canvas font-sans text-ink antialiased selection:bg-brand-soft selection:text-ink">
      {/* =====================================================================
          1. TOP HEADER — Minimal Warm Cream Bar
      ===================================================================== */}
      <header
        className="sticky top-0 z-50 border-b border-line bg-bg-canvas/92 backdrop-blur-md"
        data-purpose="dashboard-top-bar"
      >
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4 sm:px-6">
          <button
            type="button"
            onClick={() => navigate("/hub")}
            className="group flex shrink-0 cursor-pointer items-center gap-2 text-left"
            aria-label="Trang chủ Workspace Hub"
          >
            <PebbleBrandMark className="h-6.5 w-6.5" />
            <span className="text-[18px] font-extrabold tracking-[-0.03em] text-ink">
              motivo<span className="text-brand">.</span>
            </span>
          </button>

          <div className="flex min-w-0 items-center gap-2 sm:gap-2.5">
            <OllamaStatusPill />

            <button
              type="button"
              disabled={creatingWs}
              onClick={() => void handleQuickCreateWorkspace()}
              aria-label="Tạo nhanh workspace"
              className="group inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 rounded-full bg-primary px-2.5 text-xs font-semibold text-primary-fg shadow-[0_2px_10px_-3px_rgba(35,31,29,0.3)] transition-colors duration-200 hover:bg-brand hover:text-white disabled:opacity-60 sm:px-3.5"
            >
              {creatingWs ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5 transition-transform duration-200 group-hover:rotate-90" />
              )}
              <span className="hidden sm:inline">{creatingWs ? "Đang tạo..." : "Workspace mới"}</span>
            </button>

            <UserProfileMenu />
          </div>
        </div>
      </header>

      {/* =====================================================================
          2. WELCOME HERO SECTION — Prominent Warm Cream-to-Terracotta Gradient,
             Bold Greeting + Highlighted Username, 3 Compact Stat Cards & 3D Mascot
      ===================================================================== */}
      <section
        className="mx-auto w-full max-w-6xl px-4 pt-6 sm:px-6"
        data-purpose="hero-and-metrics-section"
      >
        <div className="group/hero relative overflow-hidden rounded-[28px] border border-[#EADBD0] bg-gradient-to-br from-[#FFFDFB] via-[#FAF2E8] to-[#F3D8C0]/80 px-6 py-6 ring-1 ring-inset ring-white/75 shadow-[0_18px_46px_-24px_rgba(168,82,42,0.24)] sm:px-9 sm:py-7 dark:border-line dark:from-[#26211D] dark:via-[#221D1A] dark:to-[#2F231C] dark:ring-white/5 dark:shadow-[0_18px_46px_-24px_rgba(0,0,0,0.5)]">
          {/* Subtle decorative architectural depth & warm ambient glow */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -top-20 right-12 h-64 w-64 rounded-full bg-[#E8A57B]/25 blur-3xl dark:bg-brand/15"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -right-12 -bottom-20 h-60 w-60 rounded-full border border-[#E5C6B0]/55 bg-[#F6E4D4]/55 dark:border-white/10 dark:bg-brand/10"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute top-5 right-36 hidden h-28 w-28 rounded-full border border-white/60 bg-white/25 lg:block dark:border-white/10 dark:bg-white/5"
          />

          <div className="relative z-10 grid grid-cols-1 items-center gap-6 lg:grid-cols-12">
            {/* Left: Bold Greeting, Highlighted Username & 3 Elegant Compact Stat Cards */}
            <div className="min-w-0 lg:col-span-8">
              <h1 className="text-[26px] leading-[1.16] font-extrabold tracking-[-0.03em] text-ink sm:text-[32px] lg:text-[36px]">
                {greeting()},{" "}
                <span className="relative inline-block">
                  <span className="bg-gradient-to-r from-[#C8754B] via-[#D87C48] to-[#A44A22] bg-clip-text text-transparent dark:from-[#F2AA80] dark:via-[#E08D63] dark:to-[#C8754B]">
                    {user?.name || "bạn"}
                  </span>
                  <span
                    aria-hidden="true"
                    className="absolute inset-x-0 -bottom-1 h-[3px] rounded-full bg-gradient-to-r from-brand/65 via-brand/35 to-transparent"
                  />
                </span>
              </h1>

              <p className="mt-3 max-w-lg text-[14px] leading-relaxed text-muted">
                Không gian tri thức AI cá nhân — nơi tài liệu, ghi chú và hội thoại kết nối mượt mà.
              </p>

              {/* 3 Elegant Compact Stat Cards */}
              <div className="mt-5 grid max-w-lg grid-cols-3 gap-2.5 sm:gap-3">
                {statItems.map((stat) => (
                  <div
                    key={stat.label}
                    className="flex min-w-0 items-center gap-2.5 rounded-2xl border border-white/90 bg-white/85 px-3 py-2.5 shadow-[0_6px_18px_-10px_rgba(35,31,29,0.12)] backdrop-blur-sm transition-all duration-200 hover:-translate-y-0.5 hover:bg-bg sm:gap-3 sm:px-3.5 dark:border-line dark:bg-bg/90"
                  >
                    <div className="hidden h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#FDE9DA] to-[#F6CFB4] text-[#B55B31] sm:flex dark:from-brand/25 dark:to-brand/10 dark:text-brand">
                      <stat.icon className="h-4 w-4" />
                    </div>
                    <div className="min-w-0">
                      <div className="truncate text-[17px] leading-tight font-extrabold tracking-tight text-ink tabular-nums sm:text-[18px]">
                        {stat.value}
                      </div>
                      <div className="mt-0.5 truncate text-xs font-medium text-muted">
                        {stat.label}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Right: Cute 3D Clay Mascot Companion */}
            <div className="hidden items-center justify-end lg:col-span-4 lg:flex">
              <div className="relative flex items-center justify-center pr-2">
                <div
                  aria-hidden="true"
                  className="absolute h-40 w-44 rounded-[58%_42%_52%_48%/48%_56%_44%_52%] bg-[#F4DFCC]/70 dark:bg-brand/15"
                />
                <PebbleMascot mood="wave" size="lg" className="relative z-10 h-44 w-48" />
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* =====================================================================
          3. AI KNOWLEDGE WORKSPACES — Clean Toolbar + Minimal Modern AI Cards
      ===================================================================== */}
      <main
        className="mx-auto w-full max-w-6xl flex-1 space-y-5 px-4 py-6 sm:px-6 sm:py-7"
        data-purpose="recent-workspaces-section"
      >
        {/* Header Row + Unified Minimal Toolbar */}
        <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
          <div className="flex items-center gap-2.5">
            <h2 className="text-[18px] font-bold tracking-[-0.02em] text-ink sm:text-[20px]">
              Không gian làm việc
            </h2>
            <span className="rounded-full bg-brand-soft px-2.5 py-0.5 text-xs font-semibold text-brand tabular-nums">
              {hasActiveFilters
                ? `${filteredWorkspaces.length}/${workspaces.length}`
                : filteredWorkspaces.length}
            </span>
          </div>

          {/* Unified Clean Toolbar: Search + Filter + Sort */}
          <div
            className="flex flex-wrap items-center gap-2 rounded-2xl border border-line bg-bg p-1.5 shadow-[0_2px_10px_-6px_rgba(35,31,29,0.06)] sm:flex-nowrap"
            role="toolbar"
            aria-label="Tìm kiếm, lọc và sắp xếp Workspace"
          >
            <div className="relative flex h-8 min-w-[180px] flex-1 items-center gap-2 rounded-xl bg-bg-canvas px-3 transition-all focus-within:bg-bg focus-within:ring-2 focus-within:ring-brand/20 sm:w-56 sm:flex-none">
              {showSearchingSemantic ? (
                <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-brand" />
              ) : (
                <Search className="h-3.5 w-3.5 shrink-0 text-muted" />
              )}
              <input
                ref={searchInputRef}
                value={searchQuery}
                onChange={(e) => {
                  const next = e.target.value
                  setSearchQuery(next)
                  if (!next.trim()) {
                    setSemanticResults(null)
                    setSearchingSemantic(false)
                  }
                }}
                className="w-full border-none bg-transparent text-xs text-ink placeholder:text-muted/80 outline-none focus:ring-0"
                placeholder="Tìm kiếm Workspace..."
                type="text"
              />
              {searchQuery ? (
                <button
                  type="button"
                  onClick={() => {
                    setSearchQuery("")
                    setSemanticResults(null)
                    setSearchingSemantic(false)
                    searchInputRef.current?.focus()
                  }}
                  aria-label="Xóa từ khóa tìm kiếm"
                  className="cursor-pointer rounded-full p-0.5 text-muted transition-colors hover:bg-bg-hover hover:text-ink"
                >
                  <X className="h-3 w-3" />
                </button>
              ) : null}
            </div>

            <div className="hidden h-4 w-px bg-line sm:block" />

            <DropdownMenu
              align="end"
              trigger={
                <button
                  type="button"
                  className={cn(
                    "inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 rounded-xl px-2.5 text-xs font-semibold transition-colors",
                    docFilter !== "all"
                      ? "bg-brand-soft text-brand"
                      : "text-muted hover:bg-bg-hover hover:text-ink",
                  )}
                  aria-label={`Lọc tài liệu: ${DOC_FILTER_LABELS[docFilter]}`}
                >
                  <Filter className="h-3.5 w-3.5 text-brand" />
                  <span>{docFilter === "all" ? "Lọc" : DOC_FILTER_LABELS[docFilter]}</span>
                </button>
              }
            >
              <DropdownMenuLabel>Tài liệu trong Workspace</DropdownMenuLabel>
              {(Object.keys(DOC_FILTER_LABELS) as DocFilterOption[]).map((opt) => (
                <DropdownMenuItem
                  key={opt}
                  icon={
                    <Check
                      className={cn(
                        "h-3.5 w-3.5",
                        docFilter === opt ? "text-brand" : "opacity-0",
                      )}
                    />
                  }
                  onClick={() => setDocFilter(opt)}
                >
                  {DOC_FILTER_LABELS[opt]}
                </DropdownMenuItem>
              ))}
            </DropdownMenu>

            <DropdownMenu
              align="end"
              trigger={
                <button
                  type="button"
                  className="inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 rounded-xl px-2.5 text-xs font-semibold text-muted transition-colors hover:bg-bg-hover hover:text-ink"
                  aria-label={`Sắp xếp: ${SORT_LABELS[sortOption]}`}
                >
                  <ArrowUpDown className="h-3.5 w-3.5 text-brand" />
                  <span className="text-muted">Sắp xếp:</span>
                  <span className="text-ink">{SORT_LABELS[sortOption]}</span>
                </button>
              }
            >
              <DropdownMenuLabel>Sắp xếp theo</DropdownMenuLabel>
              {(Object.keys(SORT_LABELS) as SortOption[]).map((opt) => (
                <DropdownMenuItem
                  key={opt}
                  icon={
                    <Check
                      className={cn(
                        "h-3.5 w-3.5",
                        sortOption === opt ? "text-brand" : "opacity-0",
                      )}
                    />
                  }
                  onClick={() => setSortOption(opt)}
                >
                  {SORT_LABELS[opt]}
                </DropdownMenuItem>
              ))}
            </DropdownMenu>

            {hasActiveFilters ? (
              <button
                type="button"
                onClick={resetAllFilters}
                title="Đặt lại bộ lọc"
                aria-label="Đặt lại bộ lọc"
                className="inline-flex h-8 shrink-0 cursor-pointer items-center gap-1 rounded-xl px-2 text-xs font-semibold text-brand transition-colors hover:bg-brand-soft"
              >
                <RotateCcw className="h-3 w-3" />
              </button>
            ) : null}
          </div>
        </div>

        {/* Empty Filter / Search State */}
        {hasActiveFilters && !showSearchingSemantic && filteredWorkspaces.length === 0 ? (
          <div className="flex flex-col items-center justify-center rounded-2xl border border-line bg-bg px-6 py-12 text-center">
            <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl bg-brand-soft text-brand">
              <Search className="h-4.5 w-4.5" />
            </div>
            <h3 className="text-[15px] font-bold text-ink">
              Không tìm thấy Workspace phù hợp
            </h3>
            <p className="mt-1 max-w-sm text-[13px] text-muted">
              {searchQuery.trim()
                ? `Không có kết quả cho “${searchQuery.trim()}”. Thử từ khóa khác hoặc đặt lại bộ lọc.`
                : "Thử thay đổi bộ lọc trạng thái tài liệu để xem các không gian khác."}
            </p>
            <button
              type="button"
              onClick={resetAllFilters}
              className="mt-4 inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-full border border-line bg-bg px-4 text-xs font-semibold text-ink transition-colors hover:border-brand/50 hover:bg-bg-hover"
            >
              <RotateCcw className="h-3 w-3" />
              <span>Đặt lại bộ lọc</span>
            </button>
          </div>
        ) : null}

        {/* Balanced AI Workspace Grid: 3 cols Desktop, 2 Tablet, 1 Mobile */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 lg:gap-5">
          {filteredWorkspaces.map((w, idx) => {
            const wsDocs = documents.filter((d) => d.workspaceId === w.id)
            const wsConvs = conversations.filter((c) => c.workspaceId === w.id)
            const docCount = w.docCount ?? wsDocs.length
            const convCount = w.conversationCount ?? wsConvs.length
            const accent = getWorkspaceAccent(w.category, idx)

            return (
              <article
                key={w.id}
                className={cn(
                  "group relative flex h-full min-h-[208px] flex-col rounded-2xl border border-line bg-bg",
                  "shadow-[0_1px_2px_rgba(35,31,29,0.03),0_8px_20px_-14px_rgba(35,31,29,0.08)]",
                  "transition-[transform,box-shadow,border-color] duration-250 ease-out hover:z-20 focus-within:z-20 hover:-translate-y-0.5 hover:shadow-[0_16px_34px_-18px_rgba(35,31,29,0.18)]",
                  accent.hoverGlow,
                )}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "pointer-events-none absolute inset-x-4 top-0 z-10 h-[2.5px] rounded-full opacity-35 transition-opacity duration-250 group-hover:opacity-100",
                    accent.accentLine,
                  )}
                />

                <button
                  type="button"
                  onClick={() => handleEnterWorkspace(w, false)}
                  aria-label={`Mở không gian làm việc ${w.name}`}
                  className="flex h-full min-h-[208px] w-full cursor-pointer flex-col rounded-2xl p-5 text-left focus-visible:outline-2 focus-visible:outline-brand"
                >
                  <div className="flex w-full items-center justify-between gap-2 pr-7">
                    <div className="relative">
                      <div
                        className={cn(
                          "flex h-9 w-9 items-center justify-center rounded-xl border transition-all duration-200",
                          accent.emblemBg,
                          accent.emblemText,
                          accent.emblemBorder,
                          accent.emblemHover,
                        )}
                      >
                        <AIWorkspaceEmblem category={w.category} index={idx} />
                      </div>
                      {docCount > 0 ? (
                        <span
                          title="Đã có tri thức sẵn sàng hỏi đáp AI"
                          className={cn(
                            "absolute -right-0.5 -bottom-0.5 h-2.5 w-2.5 rounded-full ring-2 ring-bg",
                            accent.dot,
                          )}
                        />
                      ) : null}
                    </div>

                    <span className="inline-flex items-center gap-1 text-[11.5px] font-medium text-muted">
                      <Clock className="h-3 w-3 opacity-75" />
                      {relativeTime(w.updatedAt)}
                    </span>
                  </div>

                  <div className="mt-4 w-full flex-1">
                    <h3
                      className="truncate text-[16.5px] leading-snug font-bold tracking-[-0.02em] text-ink transition-colors duration-200 group-hover:text-brand"
                      title={w.name}
                    >
                      {w.name}
                    </h3>
                    <p
                      className="mt-1.5 line-clamp-2 min-h-[42px] text-[13px] leading-[1.6] text-muted"
                      title={w.description || undefined}
                    >
                      {w.description || "Không gian tri thức AI độc lập cho tài liệu và hội thoại chuyên sâu."}
                    </p>
                  </div>

                  <div className="mt-4 flex w-full items-center justify-between gap-2 border-t border-line pt-3.5">
                    <div className="flex items-center gap-3.5 text-xs font-medium text-muted tabular-nums">
                      <span className="inline-flex items-center gap-1.5">
                        <FileText
                          className={cn(
                            "h-3.5 w-3.5",
                            docCount > 0 ? accent.emblemText : "text-muted/60",
                          )}
                        />
                        <span>{docCount} tài liệu</span>
                      </span>
                      <span className="inline-flex items-center gap-1.5">
                        <MessageSquare
                          className={cn(
                            "h-3.5 w-3.5",
                            convCount > 0 ? "text-muted" : "text-muted/60",
                          )}
                        />
                        <span>{convCount} hội thoại</span>
                      </span>
                    </div>

                    <ArrowUpRight
                      aria-hidden="true"
                      className="h-4 w-4 shrink-0 text-muted/50 opacity-40 transition-all duration-200 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-brand group-hover:opacity-100"
                    />
                  </div>
                </button>

                <div className="absolute top-4 right-4 z-20">
                  <DropdownMenu
                    align="end"
                    trigger={
                      <button
                        type="button"
                        className="cursor-pointer rounded-lg p-1 text-muted transition-colors hover:bg-bg-hover hover:text-ink"
                        title="Tùy chọn"
                        aria-label={`Tùy chọn cho ${w.name}`}
                      >
                        <MoreHorizontal className="h-4 w-4" />
                      </button>
                    }
                  >
                    <DropdownMenuItem
                      icon={<FolderKanban className="h-3.5 w-3.5" />}
                      onClick={() => handleEnterWorkspace(w, false)}
                    >
                      Mở Workspace
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      icon={<MessageSquare className="h-3.5 w-3.5" />}
                      onClick={() => handleEnterWorkspace(w, true)}
                    >
                      Hỏi đáp AI trong workspace
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      icon={<Pencil className="h-3.5 w-3.5" />}
                      onClick={() => setEditTarget(w)}
                    >
                      Đổi tên &amp; mô tả
                    </DropdownMenuItem>
                    {authenticated && docCount > 0 ? (
                      <DropdownMenuItem
                        icon={<Sparkles className="h-3.5 w-3.5" />}
                        onClick={async () => {
                          toast({
                            title: "AI đang phân tích tài liệu...",
                            description: `Đang tổng hợp tiêu đề & mô tả cho "${w.name}".`,
                            tone: "info",
                          })
                          try {
                            const res = await generateWorkspaceMetadataApi(w.id)
                            if (res.workspace) {
                              mergeWorkspaces([res.workspace])
                              setSemanticResults((prev) =>
                                prev
                                  ? prev.map((item) => (item.id === w.id ? res.workspace! : item))
                                  : null,
                              )
                              toast({
                                title: res.source === "ai" ? "Đã cập nhật bằng AI" : "Đã cập nhật metadata",
                                description: res.workspace.name,
                                tone: res.source === "ai" ? "success" : "warning",
                              })
                            }
                          } catch (err) {
                            toast({
                              title: "Không thể tạo lại mô tả AI",
                              description: err instanceof Error ? err.message : "Lỗi kết nối backend",
                              tone: "error",
                            })
                          }
                        }}
                      >
                        Tạo lại tiêu đề &amp; mô tả AI
                      </DropdownMenuItem>
                    ) : null}
                    <DropdownMenuSeparator />
                    <DropdownMenuItem
                      tone="danger"
                      icon={<Trash2 className="h-3.5 w-3.5" />}
                      onClick={() => setDeleteTarget(w)}
                    >
                      Xóa workspace
                    </DropdownMenuItem>
                  </DropdownMenu>
                </div>
              </article>
            )
          })}

          {/* Create New AI Workspace Card */}
          <button
            type="button"
            disabled={creatingWs}
            onClick={() => void handleQuickCreateWorkspace()}
            className="group flex h-full min-h-[208px] cursor-pointer flex-col items-center justify-center rounded-2xl border border-dashed border-line bg-bg-secondary/60 p-5 text-center transition-[transform,box-shadow,border-color,background-color] duration-250 ease-out hover:-translate-y-0.5 hover:border-brand hover:bg-bg hover:shadow-[0_14px_30px_-16px_rgba(35,31,29,0.14)] disabled:opacity-60"
          >
            <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl border border-brand/25 bg-brand-soft text-brand transition-colors duration-200 group-hover:border-brand group-hover:bg-brand group-hover:text-white">
              {creatingWs ? (
                <Loader2 className="h-5 w-5 animate-spin" />
              ) : (
                <Plus className="h-5 w-5 transition-transform duration-200 group-hover:rotate-90" />
              )}
            </div>
            <h3 className="text-[15.5px] font-bold tracking-[-0.015em] text-ink">
              {creatingWs ? "Đang khởi tạo..." : "Tạo Workspace mới"}
            </h3>
            <p className="mt-1 max-w-[230px] text-[13px] leading-relaxed text-muted">
              Bắt đầu một không gian tri thức AI độc lập cho dự án hoặc môn học mới.
            </p>
          </button>
        </div>
      </main>

      {/* Minimal Warm Footer */}
      <footer className="mt-auto border-t border-line bg-bg-canvas py-5">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-2 px-4 text-xs text-muted sm:flex-row sm:px-6">
          <div className="flex items-center gap-2">
            <PebbleBrandMark className="h-4.5 w-4.5" />
            <span className="font-bold text-ink">
              motivo<span className="text-brand">.</span>
            </span>
            <span>— Không gian tri thức AI cá nhân</span>
          </div>
          <span>&copy; 2026 Motivo Workspace. All rights reserved.</span>
        </div>
      </footer>

      {/* Dialog: Edit Workspace */}
      <NameDialog
        open={Boolean(editTarget)}
        title="Đổi tên &amp; mô tả Workspace"
        initialName={editTarget?.name ?? ""}
        initialDescription={editTarget?.description ?? ""}
        showDescription
        validate={validateWorkspaceName(editTarget?.id)}
        onClose={() => setEditTarget(null)}
        confirmLabel="Lưu thay đổi"
        onSubmit={async (name, description) => {
          if (!editTarget) return
          try {
            if (authenticated) await updateWorkspaceApi(editTarget.id, name, description)
            updateWorkspace(editTarget.id, { name, description })
            toast({ title: "Đã cập nhật Workspace", tone: "success" })
          } catch (err) {
            toast({
              title: "Không thể cập nhật Workspace",
              description: err instanceof Error ? err.message : "Lỗi kết nối backend",
              tone: "error",
            })
          }
          setEditTarget(null)
        }}
      />

      {/* Dialog: Delete Workspace */}
      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Xóa Workspace"
        description={`Bạn có chắc chắn muốn xóa "${deleteTarget?.name}"? Toàn bộ tài liệu và hội thoại bên trong sẽ bị gỡ bỏ.`}
        confirmLabel="Xóa vĩnh viễn"
        onClose={() => setDeleteTarget(null)}
        onConfirm={async () => {
          if (!deleteTarget) return
          if (deleteTarget.id === "default") {
            toast({ title: "Không thể xóa workspace mặc định", tone: "error" })
            return
          }
          try {
            if (authenticated) await deleteWorkspaceApi(deleteTarget.id)
            deleteWorkspace(deleteTarget.id)
            toast({ title: "Đã xóa Workspace", description: deleteTarget.name, tone: "info" })
          } catch (err) {
            toast({
              title: "Không thể xóa Workspace",
              description: err instanceof Error ? err.message : "Lỗi kết nối backend",
              tone: "error",
            })
          }
          setDeleteTarget(null)
        }}
      />
    </div>
  )
}
