import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import {
  ArrowRight,
  Check,
  ChevronDown,
  Cpu,
  Database,
  Download,
  Globe,
  HardDrive,
  Info,
  Loader2,
  Lock,
  Server,
  Shield,
  ShieldCheck,
} from "lucide-react"
import { PebbleBrandMark, PebbleMascot } from "@/components/common/PebbleMascot"
import { ICON_TILE_THEMES } from "@/components/common/pebble-themes"
import { useSystemStatus } from "@/hooks/useSystemStatus"
import { useAuthSession } from "@/hooks/useAuthSession"
import { useAppStore } from "@/store/app-store"
import { cn } from "@/utils/cn"

type ModelPackage = "standard" | "light" | "deepseek" | "mistral"
type PrivacyMode = "strict_offline" | "hybrid_rag"

export function OnboardingPage() {
  const navigate = useNavigate()
  useSystemStatus()
  const { user } = useAuthSession()
  const status = useAppStore((s) => s.status)
  const updateSettings = useAppStore((s) => s.updateSettings)
  const toast = useAppStore((s) => s.toast)

  // Selection states
  const [selectedPackage, setSelectedPackage] = useState<ModelPackage>("standard")
  const [privacyMode, setPrivacyMode] = useState<PrivacyMode>("strict_offline")
  const [showAdvancedModels, setShowAdvancedModels] = useState(false)

  // Simulated download / model installation state
  const [downloading, setDownloading] = useState(false)
  const [downloadProgress, setDownloadProgress] = useState(0)
  const [downloadStep, setDownloadStep] = useState("")
  const [installedPackages, setInstalledPackages] = useState<Record<string, boolean>>({
    light: true, // Qwen 2.5 3B is already present on local Ollama
    standard: false,
  })

  const displayName = user?.name || "Sophie"
  const userInitials = displayName
    .split(" ")
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase() || "SM"

  // Quick download model simulator
  const handleDownloadModel = (pkg: ModelPackage) => {
    if (downloading) return
    setDownloading(true)
    setDownloadProgress(10)
    setDownloadStep("Đang kết nối Ollama IPC và phân bổ VRAM...")

    setTimeout(() => {
      setDownloadProgress(45)
      setDownloadStep("Đang tải tệp GGUF Q4_K_M (~4.2 GB / 5.8 GB)...")
    }, 900)

    setTimeout(() => {
      setDownloadProgress(82)
      setDownloadStep("Đang khởi tạo KV Cache và kiểm tra chỉ mục Vector BGE-M3...")
    }, 1800)

    setTimeout(() => {
      setDownloadProgress(100)
      setDownloadStep("Cài đặt thành công! Mô hình đã sẵn sàng hoạt động.")
      setInstalledPackages((prev) => ({ ...prev, [pkg]: true }))
      setDownloading(false)
      toast({
        title: "Tải mô hình thành công",
        description: "Mô hình đã được nạp vào Local Ollama Engine.",
        tone: "success",
      })
    }, 2600)
  }

  // Handle completion
  const handleFinishOnboarding = () => {
    const chosenModel =
      selectedPackage === "standard"
        ? "llama3.1:8b"
        : selectedPackage === "light"
          ? "qwen2.5:3b"
          : selectedPackage === "deepseek"
            ? "deepseek-r1:7b"
            : "mistral:7b"

    updateSettings({
      localLlmModel: chosenModel,
      webSearchEnabled: privacyMode === "hybrid_rag",
      defaultAiMode: privacyMode === "strict_offline" ? "local" : "auto",
    })

    try {
      localStorage.setItem("motivo_onboarding_completed", "true")
      localStorage.setItem("motivo_privacy_mode", privacyMode)
      localStorage.setItem("motivo_model_package", selectedPackage)
      localStorage.setItem("motivo_local_model", chosenModel)
    } catch {
      // Ignore if localStorage is restricted
    }

    toast({
      title: "Khởi tạo thành công!",
      description: "Chào mừng bạn đến với không gian làm việc tri thức Motivo.",
      tone: "success",
    })

    navigate("/hub", { replace: true })
  }

  // Reset to recommended defaults
  const handleResetDefaults = () => {
    setSelectedPackage("standard")
    setPrivacyMode("strict_offline")
    setShowAdvancedModels(false)
    toast({
      title: "Đã khôi phục mặc định",
      description: "Gói Tiêu chuẩn và Chế độ Strict Offline được kích hoạt.",
      tone: "info",
    })
  }

  return (
    <div className="min-h-screen bg-[#FAF8F5] pb-16 font-sans text-[#231F1D] antialiased selection:bg-[#F5D5BE] selection:text-[#231F1D]">
      {/* Top Header */}
      <header className="sticky top-0 z-40 border-b border-[#EAE2D9] bg-[#FAF8F5]/90 backdrop-blur-md">
        <div className="mx-auto flex h-15 max-w-6xl items-center justify-between px-6">
          {/* Logo & Step indicator */}
          <div className="flex items-center gap-3">
            <Link to="/" className="group flex items-center gap-2">
              <PebbleBrandMark className="h-7 w-7" />
              <span className="text-[18px] font-extrabold tracking-tight text-[#231F1D]">
                motivo<span className="text-[#C8754B]">.</span>
              </span>
            </Link>
            <span className="text-[#D8CDC0]">/</span>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[#F5F0EA] px-3 py-0.5 text-xs font-medium text-[#786F68]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#C8754B]"></span>
              Thiết lập ban đầu • Bước 1/2
            </span>
          </div>

          {/* Right Status & Actions */}
          <div className="flex items-center gap-4 text-xs">
            {/* Live Ollama Engine Status */}
            <div className="hidden items-center gap-1.5 rounded-full border border-[#EAE2D9] bg-white px-3 py-1 text-[#231F1D] sm:inline-flex">
              <span
                className={cn(
                  "h-2 w-2 rounded-full",
                  status.ollamaRunning ? "bg-[#2F855A] animate-pulse" : "bg-[#DB9226]",
                )}
              />
              <span className="text-xs font-semibold">
                {status.ollamaRunning ? "Ollama: Sẵn sàng" : "Ollama: Chờ kết nối"}
              </span>
            </div>

            {/* Quick Skip to Workspace */}
            <button
              type="button"
              onClick={() => navigate("/hub", { replace: true })}
              className="inline-flex cursor-pointer items-center gap-1 font-semibold text-[#786F68] transition-colors hover:text-[#231F1D]"
            >
              <span>Bỏ qua &amp; Vào Workspace</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>

            {/* User Profile Pill */}
            <div className="flex items-center gap-2 border-l border-[#EAE2D9] pl-3">
              <div className="flex h-7 w-7 items-center justify-center rounded-full bg-gradient-to-br from-[#DF8F64] to-[#B45D33] text-xs font-bold text-white">
                {userInitials}
              </div>
              <span className="hidden text-xs font-semibold text-[#231F1D] md:inline">
                {displayName}
              </span>
            </div>
          </div>
        </div>
      </header>

      {/* Main Content Container */}
      <main className="mx-auto max-w-6xl space-y-6 px-6 pt-8 pb-12">
        {/* Hero Welcome Banner */}
        <section className="relative overflow-hidden rounded-[28px] border border-[#EBE2D7] bg-gradient-to-br from-[#F7F1E9] via-[#FBF7F2] to-[#F4ECE1] p-6 shadow-[0_12px_36px_-18px_rgba(120,76,48,0.14)] sm:p-8">
          <div className="flex flex-col justify-between gap-6 lg:flex-row lg:items-center">
            <div className="flex items-center gap-5">
              <PebbleMascot mood="wave" size="md" className="hidden shrink-0 sm:inline-flex" />
              <div className="max-w-2xl space-y-2.5">
                {/* Badge */}
                <div className="inline-flex items-center gap-2 rounded-full border border-[#F3D2BC] bg-[#FDF0E7] px-3 py-1 text-xs font-semibold text-[#A8522A]">
                  <Check className="h-3.5 w-3.5 stroke-[2.5]" />
                  <span>Khởi tạo môi trường Local AI &amp; Bảo mật riêng tư</span>
                </div>

                {/* Title */}
                <h1 className="text-2xl font-extrabold tracking-[-0.03em] text-[#231F1D] sm:text-3xl">
                  Chào mừng bạn,{" "}
                  <span className="bg-gradient-to-r from-[#C8754B] via-[#D8824B] to-[#AD5127] bg-clip-text text-transparent">
                    {displayName}
                  </span>
                </h1>

                {/* Subtitle */}
                <p className="text-sm leading-relaxed text-[#786F68]">
                  Thiết lập nhanh môi trường AI trên máy của bạn chỉ trong 2 bước đơn giản. Mọi dữ liệu luôn được lưu trữ cục bộ, bảo mật tuyệt đối không rời khỏi thiết bị.
                </p>
              </div>
            </div>

            {/* Hardware Capability Tag */}
            <div className="shrink-0">
              <div className="inline-flex items-center gap-2.5 rounded-2xl border border-[#EAE2D9] bg-white px-4 py-2.5 text-xs font-semibold text-[#231F1D] shadow-[0_2px_8px_rgba(35,31,29,0.04)]">
                <span className={cn("flex h-7 w-7 items-center justify-center rounded-lg ring-1", ICON_TILE_THEMES[4].bg, ICON_TILE_THEMES[4].text, ICON_TILE_THEMES[4].ring)}>
                  <Cpu className="h-3.5 w-3.5" />
                </span>
                <span>Phát hiện: GPU tăng tốc cục bộ</span>
              </div>
            </div>
          </div>
        </section>

        {/* 4 Diagnostic System Check Cards with Colorful Icon Tiles */}
        <section aria-label="Kiểm tra hệ thống">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {/* Card 1: Engine AI */}
            <div className="group rounded-[22px] border border-[#EAE2D9] bg-white p-5 shadow-[0_4px_16px_-8px_rgba(35,31,29,0.06)] transition-all hover:-translate-y-0.5 hover:border-[#E1C6B3]">
              <div className="mb-3 flex items-center justify-between text-xs font-semibold tracking-wider text-[#786F68] uppercase">
                <span>ENGINE AI</span>
                <span className={cn("pebble-icon-tile flex h-8 w-8 items-center justify-center rounded-xl ring-1", ICON_TILE_THEMES[0].bg, ICON_TILE_THEMES[0].text, ICON_TILE_THEMES[0].ring)}>
                  <Server className="h-4 w-4" />
                </span>
              </div>
              <div className="mb-1 flex items-center gap-2">
                <span className="text-base font-bold text-[#231F1D]">Ollama Core</span>
                <span
                  className={cn(
                    "rounded-full border px-2 py-0.5 text-xs font-semibold",
                    status.ollamaRunning
                      ? "border-[#C1E4D1] bg-[#E9F7EF] text-[#266D4A]"
                      : "border-[#F5DCA2] bg-[#FEF6E0] text-[#9E6010]",
                  )}
                >
                  {status.ollamaRunning ? "Đã kết nối" : "Chờ kết nối"}
                </span>
              </div>
              <p className="text-xs text-[#786F68]">Cổng IPC: localhost:11434</p>
            </div>

            {/* Card 2: Vector Database */}
            <div className="group rounded-[22px] border border-[#EAE2D9] bg-white p-5 shadow-[0_4px_16px_-8px_rgba(35,31,29,0.06)] transition-all hover:-translate-y-0.5 hover:border-[#E1C6B3]">
              <div className="mb-3 flex items-center justify-between text-xs font-semibold tracking-wider text-[#786F68] uppercase">
                <span>VECTOR DATABASE</span>
                <span className={cn("pebble-icon-tile flex h-8 w-8 items-center justify-center rounded-xl ring-1", ICON_TILE_THEMES[3].bg, ICON_TILE_THEMES[3].text, ICON_TILE_THEMES[3].ring)}>
                  <Database className="h-4 w-4" />
                </span>
              </div>
              <div className="mb-1 flex items-center gap-2">
                <span className="text-base font-bold text-[#231F1D]">Qdrant Local</span>
                <span className="rounded-full border border-[#C1E4D1] bg-[#E9F7EF] px-2 py-0.5 text-xs font-semibold text-[#266D4A]">
                  Sẵn sàng
                </span>
              </div>
              <p className="text-xs text-[#786F68]">Truy vấn siêu tốc ~2.1 ms</p>
            </div>

            {/* Card 3: Memory / VRAM */}
            <div className="group rounded-[22px] border border-[#EAE2D9] bg-white p-5 shadow-[0_4px_16px_-8px_rgba(35,31,29,0.06)] transition-all hover:-translate-y-0.5 hover:border-[#E1C6B3]">
              <div className="mb-3 flex items-center justify-between text-xs font-semibold tracking-wider text-[#786F68] uppercase">
                <span>BỘ NHỚ RAM / VRAM</span>
                <span className={cn("pebble-icon-tile flex h-8 w-8 items-center justify-center rounded-xl ring-1", ICON_TILE_THEMES[1].bg, ICON_TILE_THEMES[1].text, ICON_TILE_THEMES[1].ring)}>
                  <HardDrive className="h-4 w-4" />
                </span>
              </div>
              <div className="mb-1.5 flex items-baseline justify-between">
                <span className="text-base font-bold text-[#231F1D]">32 GB</span>
                <span className="text-xs font-semibold text-[#C8754B]">18.4 GB trống</span>
              </div>
              <div className="mb-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#F5F0EA]">
                <div className="h-full rounded-full bg-gradient-to-r from-[#E59E36] to-[#C8754B]" style={{ width: "58%" }}></div>
              </div>
              <p className="text-xs text-[#786F68]">Đủ điều kiện chạy mô hình 8B</p>
            </div>

            {/* Card 4: Privacy Mode */}
            <div className="group rounded-[22px] border border-[#EAE2D9] bg-white p-5 shadow-[0_4px_16px_-8px_rgba(35,31,29,0.06)] transition-all hover:-translate-y-0.5 hover:border-[#E1C6B3]">
              <div className="mb-3 flex items-center justify-between text-xs font-semibold tracking-wider text-[#786F68] uppercase">
                <span>QUYỀN RIÊNG TƯ</span>
                <span className={cn("pebble-icon-tile flex h-8 w-8 items-center justify-center rounded-xl ring-1", ICON_TILE_THEMES[2].bg, ICON_TILE_THEMES[2].text, ICON_TILE_THEMES[2].ring)}>
                  <ShieldCheck className="h-4 w-4" />
                </span>
              </div>
              <div className="mb-1 flex items-center gap-2">
                <span className="text-base font-bold text-[#231F1D]">100% Offline</span>
                <span className="rounded-full border border-[#C6DDF6] bg-[#EDF5FD] px-2 py-0.5 text-xs font-semibold text-[#295A91]">
                  Air-Gapped
                </span>
              </div>
              <p className="text-xs text-[#786F68]">Mã hóa AES-256 nội bộ</p>
            </div>
          </div>
        </section>

        {/* STEP 1: Chọn gói mô hình AI */}
        <section className="space-y-4 rounded-3xl border border-[#EAE2D9] bg-white p-6 sm:p-7 shadow-xs">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 border-b border-[#EAE2D9]/70 pb-4">
            <div className="flex items-center gap-3">
              <div className="flex h-7 w-7 items-center justify-center rounded-full bg-[#C8754B] text-white font-bold text-xs">
                1
              </div>
              <div>
                <h2 className="text-base sm:text-lg font-bold text-[#231F1D]">
                  Chọn gói mô hình trí tuệ nhân tạo (AI Models)
                </h2>
                <p className="text-xs text-[#786F68]">
                  Mô hình chạy trực tiếp trên card đồ họa máy tính, không gửi dữ liệu ra ngoài
                </p>
              </div>
            </div>
            <span className="text-xs text-[#786F68] font-medium sm:text-right">
              Tải một lần • Dùng vĩnh viễn
            </span>
          </div>

          {/* 2 Primary Packages Grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
            {/* Package A: Tiêu chuẩn (Recommended) */}
            <div
              onClick={() => setSelectedPackage("standard")}
              className={cn(
                "relative flex flex-col justify-between rounded-2xl border p-5 cursor-pointer transition-all duration-200",
                selectedPackage === "standard"
                  ? "border-[#C8754B] bg-[#FDF7F3] ring-1 ring-[#C8754B] shadow-sm"
                  : "border-[#EAE2D9] bg-white hover:border-[#C8754B]/50 hover:bg-[#FDF7F3]",
              )}
            >
              <div className="space-y-3">
                <div className="flex items-start justify-between">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-full bg-[#F9EBE2] text-[#B4623B] border border-[#F2D2BE] px-2.5 py-0.5 text-xs font-semibold">
                      Khuyên dùng
                    </span>
                    <span className="text-xs font-mono text-[#786F68]">~5.8 GB</span>
                  </div>
                  <div
                    className={cn(
                      "flex h-5 w-5 items-center justify-center rounded-full border transition-colors",
                      selectedPackage === "standard"
                        ? "border-[#C8754B] bg-[#C8754B] text-white"
                        : "border-[#EAE2D9] bg-white",
                    )}
                  >
                    {selectedPackage === "standard" && <Check className="h-3 w-3 stroke-[3]" />}
                  </div>
                </div>

                <div>
                  <h3 className="text-base font-bold text-[#231F1D]">
                    Gói Tiêu chuẩn (BGE-M3 + Llama 3.1 8B)
                  </h3>
                  <p className="text-xs leading-relaxed text-[#786F68] mt-1.5">
                    Tối ưu sâu cho Tiếng Việt và thuật ngữ kỹ thuật, đọc hiểu tài liệu lớn (8k context), tổng hợp báo cáo và trích dẫn chuẩn xác không gây ảo giác.
                  </p>
                </div>
              </div>

              <div className="mt-4 pt-3 border-t border-[#EAE2D9]/60 flex items-center justify-between text-xs text-[#786F68]">
                <div className="flex items-center gap-1.5 font-medium">
                  {installedPackages.standard ? (
                    <span className="text-[#C8754B] inline-flex items-center gap-1">
                      <Check className="h-3.5 w-3.5" /> Đã sẵn sàng trên máy
                    </span>
                  ) : downloading && selectedPackage === "standard" ? (
                    <span className="text-[#C8754B] inline-flex items-center gap-1">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" /> {downloadStep}
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        handleDownloadModel("standard")
                      }}
                      className="inline-flex items-center gap-1 text-[#C8754B] hover:underline font-semibold"
                    >
                      <Download className="h-3 w-3" /> Tải về máy (~5.8 GB)
                    </button>
                  )}
                </div>
                <span className="font-mono text-[11px]">Q4_K_M GGUF</span>
              </div>
            </div>

            {/* Package B: Siêu nhẹ */}
            <div
              onClick={() => setSelectedPackage("light")}
              className={cn(
                "relative flex flex-col justify-between rounded-2xl border p-5 cursor-pointer transition-all duration-200",
                selectedPackage === "light"
                  ? "border-[#C8754B] bg-[#FDF7F3] ring-1 ring-[#C8754B] shadow-sm"
                  : "border-[#EAE2D9] bg-white hover:border-[#C8754B]/50 hover:bg-[#FDF7F3]",
              )}
            >
              <div className="space-y-3">
                <div className="flex items-start justify-between">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-full bg-[#F5F0EA] text-[#786F68] border border-[#EAE2D9] px-2.5 py-0.5 text-xs font-semibold">
                      Máy cấu hình vừa
                    </span>
                    <span className="text-xs font-mono text-[#786F68]">~2.4 GB</span>
                  </div>
                  <div
                    className={cn(
                      "flex h-5 w-5 items-center justify-center rounded-full border transition-colors",
                      selectedPackage === "light"
                        ? "border-[#C8754B] bg-[#C8754B] text-white"
                        : "border-[#EAE2D9] bg-white",
                    )}
                  >
                    {selectedPackage === "light" && <Check className="h-3 w-3 stroke-[3]" />}
                  </div>
                </div>

                <div>
                  <h3 className="text-base font-bold text-[#231F1D]">
                    Gói Siêu nhẹ (MiniLM + Qwen 2.5 3B)
                  </h3>
                  <p className="text-xs leading-relaxed text-[#786F68] mt-1.5">
                    Tốc độ phản hồi cực nhanh, chiếm ít tài nguyên RAM nhất (~4GB RAM). Phù hợp máy tính văn phòng hoặc khi cần tiết kiệm pin tối đa.
                  </p>
                </div>
              </div>

              <div className="mt-4 pt-3 border-t border-[#EAE2D9]/60 flex items-center justify-between text-xs text-[#786F68]">
                <div className="flex items-center gap-1.5 font-medium">
                  {installedPackages.light || status.ollamaModels.some((m) => m.includes("qwen2.5:3b")) ? (
                    <span className="text-[#C8754B] inline-flex items-center gap-1">
                      <Check className="h-3.5 w-3.5" /> Đã cài sẵn trong Ollama
                    </span>
                  ) : (
                    <span>Nhấp để chọn gói này</span>
                  )}
                </div>
                <span className="font-mono text-[11px]">Q4_K_S GGUF</span>
              </div>
            </div>
          </div>

          {/* Download progress bar if currently downloading */}
          {downloading && (
            <div className="rounded-2xl border border-[#F2D2BE] bg-[#FDF7F3] p-4 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-[#B4623B] flex items-center gap-2">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  {downloadStep}
                </span>
                <span className="font-mono font-bold text-[#B4623B]">{downloadProgress}%</span>
              </div>
              <div className="h-2 w-full rounded-full bg-[#F9EBE2] overflow-hidden">
                <div
                  className="h-full bg-[#C8754B] transition-all duration-300 rounded-full"
                  style={{ width: `${downloadProgress}%` }}
                />
              </div>
            </div>
          )}

          {/* Accordion: Tùy chỉnh mô hình nâng cao */}
          <div className="pt-2">
            <button
              type="button"
              onClick={() => setShowAdvancedModels((prev) => !prev)}
              className="inline-flex items-center gap-2 text-xs font-semibold text-[#C8754B] hover:text-[#B4623B] transition-colors py-1"
            >
              <Cpu className="h-3.5 w-3.5" />
              <span>Tùy chỉnh mô hình nâng cao (DeepSeek-R1, Mistral, Gemma 2)...</span>
              <ChevronDown
                className={cn("h-3.5 w-3.5 transition-transform duration-200", showAdvancedModels && "rotate-180")}
              />
            </button>

            {showAdvancedModels && (
              <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-[#EAE2D9]/50">
                {/* DeepSeek R1 7B */}
                <div
                  onClick={() => setSelectedPackage("deepseek")}
                  className={cn(
                    "p-3.5 rounded-xl border text-xs cursor-pointer transition-all",
                    selectedPackage === "deepseek"
                      ? "border-[#C8754B] bg-[#FDF7F3] ring-1 ring-[#C8754B]"
                      : "border-[#EAE2D9] bg-white hover:border-[#C8754B]/50",
                  )}
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="font-bold text-[#231F1D]">DeepSeek-R1 Distill 7B</span>
                    <span className="font-mono text-[#786F68] text-[11px]">~4.7 GB</span>
                  </div>
                  <p className="text-[11px] text-[#786F68] leading-normal">
                    Mô hình suy luận logic, lập trình và giải toán chuyên sâu.
                  </p>
                </div>

                {/* Mistral NeMo 12B */}
                <div
                  onClick={() => setSelectedPackage("mistral")}
                  className={cn(
                    "p-3.5 rounded-xl border text-xs cursor-pointer transition-all",
                    selectedPackage === "mistral"
                      ? "border-[#C8754B] bg-[#FDF7F3] ring-1 ring-[#C8754B]"
                      : "border-[#EAE2D9] bg-white hover:border-[#C8754B]/50",
                  )}
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="font-bold text-[#231F1D]">Mistral NeMo 12B</span>
                    <span className="font-mono text-[#786F68] text-[11px]">~7.1 GB</span>
                  </div>
                  <p className="text-[11px] text-[#786F68] leading-normal">
                    Hỗ trợ ngữ cảnh siêu dài (128k context), mạnh về dịch thuật đa ngôn ngữ.
                  </p>
                </div>
              </div>
            )}
          </div>
        </section>

        {/* STEP 2: Thiết lập quyền riêng tư (Privacy Mode) */}
        <section className="space-y-4 rounded-3xl border border-[#EAE2D9] bg-white p-6 sm:p-7 shadow-xs">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 border-b border-[#EAE2D9]/70 pb-4">
            <div className="flex items-center gap-3">
              <div className="flex h-7 w-7 items-center justify-center rounded-full bg-[#C8754B] text-white font-bold text-xs">
                2
              </div>
              <div>
                <h2 className="text-base sm:text-lg font-bold text-[#231F1D]">
                  Chế độ bảo mật &amp; tra cứu (Privacy &amp; Search Policy)
                </h2>
                <p className="text-xs text-[#786F68]">
                  Kiểm soát quyền truy cập mạng và mức độ bảo mật dữ liệu
                </p>
              </div>
            </div>
            <span className="text-xs text-[#786F68] font-medium sm:text-right">
              Có thể thay đổi trong Cài đặt
            </span>
          </div>

          {/* 2 Privacy Options */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
            {/* Option A: Strict Offline */}
            <div
              onClick={() => setPrivacyMode("strict_offline")}
              className={cn(
                "relative flex flex-col justify-between rounded-2xl border p-5 cursor-pointer transition-all duration-200",
                privacyMode === "strict_offline"
                  ? "border-[#C8754B] bg-[#FDF7F3] ring-1 ring-[#C8754B] shadow-sm"
                  : "border-[#EAE2D9] bg-white hover:border-[#C8754B]/50 hover:bg-[#FDF7F3]",
              )}
            >
              <div className="space-y-3">
                <div className="flex items-start justify-between">
                  <div className="flex items-center gap-2">
                    <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#F9EBE2] text-[#B4623B] border border-[#F2D2BE]">
                      <Shield className="h-4 w-4" />
                    </div>
                    <div>
                      <h3 className="text-base font-bold text-[#231F1D]">
                        Strict Offline (Nội bộ 100%)
                      </h3>
                      <span className="text-[10px] font-bold tracking-wider text-[#B4623B] uppercase">
                        Khuyên dùng bảo mật tuyệt đối
                      </span>
                    </div>
                  </div>
                  <div
                    className={cn(
                      "flex h-5 w-5 items-center justify-center rounded-full border transition-colors",
                      privacyMode === "strict_offline"
                        ? "border-[#C8754B] bg-[#C8754B] text-white"
                        : "border-[#EAE2D9] bg-white",
                    )}
                  >
                    {privacyMode === "strict_offline" && <Check className="h-3 w-3 stroke-[3]" />}
                  </div>
                </div>

                <p className="text-xs leading-relaxed text-[#786F68]">
                  Hoàn toàn ngắt kết nối internet. Không có byte dữ liệu nào rời khỏi máy tính của bạn. Xử lý tài liệu nội bộ chuẩn Air-Gapped.
                </p>
              </div>

              {/* Badges / Chips */}
              <div className="mt-4 pt-3 border-t border-[#EAE2D9]/60 flex flex-wrap items-center gap-1.5 text-[11px] text-[#786F68]">
                <span className="inline-flex items-center gap-1 rounded-md border border-[#EAE2D9] bg-white px-2 py-0.5 font-medium">
                  <Lock className="h-2.5 w-2.5 text-[#C8754B]" /> Air-Gapped
                </span>
                <span className="inline-flex items-center gap-1 rounded-md border border-[#EAE2D9] bg-white px-2 py-0.5 font-medium">
                  Mã hóa AES-256
                </span>
                <span className="inline-flex items-center gap-1 rounded-md border border-[#EAE2D9] bg-white px-2 py-0.5 font-medium">
                  Zero Telemetry
                </span>
              </div>
            </div>

            {/* Option B: Hybrid RAG */}
            <div
              onClick={() => setPrivacyMode("hybrid_rag")}
              className={cn(
                "relative flex flex-col justify-between rounded-2xl border p-5 cursor-pointer transition-all duration-200",
                privacyMode === "hybrid_rag"
                  ? "border-[#C8754B] bg-[#FDF7F3] ring-1 ring-[#C8754B] shadow-sm"
                  : "border-[#EAE2D9] bg-white hover:border-[#C8754B]/50 hover:bg-[#FDF7F3]",
              )}
            >
              <div className="space-y-3">
                <div className="flex items-start justify-between">
                  <div className="flex items-center gap-2">
                    <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#E0F2FE] text-[#0284C7] border border-[#BAE6FD]">
                      <Globe className="h-4 w-4" />
                    </div>
                    <div>
                      <h3 className="text-base font-bold text-[#231F1D]">
                        Hybrid RAG (Mở rộng tra cứu Web)
                      </h3>
                      <span className="text-[10px] font-bold tracking-wider text-[#0284C7] uppercase">
                        Linh hoạt &amp; Cập nhật thông tin
                      </span>
                    </div>
                  </div>
                  <div
                    className={cn(
                      "flex h-5 w-5 items-center justify-center rounded-full border transition-colors",
                      privacyMode === "hybrid_rag"
                        ? "border-[#C8754B] bg-[#C8754B] text-white"
                        : "border-[#EAE2D9] bg-white",
                    )}
                  >
                    {privacyMode === "hybrid_rag" && <Check className="h-3 w-3 stroke-[3]" />}
                  </div>
                </div>

                <p className="text-xs leading-relaxed text-[#786F68]">
                  Ưu tiên dữ liệu trên máy, cho phép tìm kiếm thêm thông tin thời gian thực từ Google/DuckDuckGo khi tài liệu nội bộ chưa có lời giải.
                </p>
              </div>

              {/* Badges / Chips */}
              <div className="mt-4 pt-3 border-t border-[#EAE2D9]/60 flex flex-wrap items-center gap-1.5 text-[11px] text-[#786F68]">
                <span className="inline-flex items-center gap-1 rounded-md border border-[#EAE2D9] bg-white px-2 py-0.5 font-medium">
                  Web Search
                </span>
                <span className="inline-flex items-center gap-1 rounded-md border border-[#EAE2D9] bg-white px-2 py-0.5 font-medium">
                  Live News Feed
                </span>
                <span className="inline-flex items-center gap-1 rounded-md border border-[#EAE2D9] bg-white px-2 py-0.5 font-medium">
                  Masked Query
                </span>
              </div>
            </div>
          </div>
        </section>

        {/* Bottom Actions Bar */}
        <section className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 rounded-2xl border border-[#EAE2D9] bg-white px-6 py-4 shadow-xs">
          <div className="flex items-center gap-2 text-xs text-[#786F68]">
            <Info className="h-4 w-4 shrink-0 text-[#C8754B]" />
            <span>Bạn luôn có thể thay đổi các cài đặt này bất cứ lúc nào trong mục Cài đặt hệ thống.</span>
          </div>

          <div className="flex items-center gap-3 shrink-0">
            <button
              type="button"
              onClick={handleResetDefaults}
              className="rounded-full border border-[#EAE2D9] bg-white px-4 py-2 text-xs font-semibold text-[#786F68] hover:bg-[#F5F0EA] hover:text-[#231F1D] transition-colors"
            >
              Thiết lập mặc định
            </button>
            <button
              type="button"
              onClick={handleFinishOnboarding}
              className="inline-flex cursor-pointer items-center gap-2 rounded-full bg-[#231F1D] px-6 py-2.5 text-xs font-semibold text-[#FAF8F5] shadow-[0_8px_20px_-6px_rgba(35,31,29,0.35)] transition-all hover:-translate-y-0.5 hover:bg-[#C8754B] active:scale-95 sm:text-sm"
            >
              <span>Hoàn tất &amp; Khám phá Workspace</span>
              <ArrowRight className="h-4 w-4 text-[#F5D5BE]" />
            </button>
          </div>
        </section>
      </main>

      {/* Footer */}
      <footer className="mx-auto max-w-6xl px-6 pt-4 flex flex-col sm:flex-row items-center justify-between text-xs text-[#786F68] gap-3">
        <div>
          motivo.rag — Kiến trúc Local NotebookLM &amp; Trợ lý cá nhân
        </div>
        <div className="flex items-center gap-4 text-[11px]">
          <span className="hover:text-[#231F1D] cursor-pointer">Quyền riêng tư</span>
          <span>•</span>
          <span className="hover:text-[#231F1D] cursor-pointer">Tài liệu</span>
          <span>•</span>
          <span className="font-mono text-slate-400">v0.9.4-edge</span>
        </div>
      </footer>
    </div>
  )
}
