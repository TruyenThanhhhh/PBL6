import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import {
  ArrowRight,
  Check,
  ChevronDown,
  ChevronUp,
  Globe,
  Info,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react"
import { PebbleBrandMark, PebbleMascot } from "@/components/common/PebbleMascot"
import { useSystemStatus } from "@/hooks/useSystemStatus"
import { useAuthSession } from "@/hooks/useAuthSession"
import { useAppStore } from "@/store/app-store"
import { cn } from "@/utils/cn"

type AssistantPreset = "auto" | "fast"
type PrivacyMode = "strict_offline" | "hybrid_rag"

export function OnboardingPage() {
  const navigate = useNavigate()
  useSystemStatus()
  const { user } = useAuthSession()
  const status = useAppStore((s) => s.status)
  const updateSettings = useAppStore((s) => s.updateSettings)
  const toast = useAppStore((s) => s.toast)

  // Beginner-friendly selection states (no fake download simulation)
  const [selectedPreset, setSelectedPreset] = useState<AssistantPreset>("auto")
  const [customModel, setCustomModel] = useState<string>("")
  const [privacyMode, setPrivacyMode] = useState<PrivacyMode>("strict_offline")
  const [showTechDetails, setShowTechDetails] = useState(false)
  const [showAdvancedModels, setShowAdvancedModels] = useState(false)

  const displayName = user?.name || "bạn"
  const userInitials =
    (user?.name || "M")
      .split(" ")
      .filter(Boolean)
      .map((w) => w[0])
      .join("")
      .slice(0, 2)
      .toUpperCase() || "M"

  const installedModels = status.ollamaModels ?? []
  const isAiReady = Boolean(status.ollamaRunning)
  const totalRamGb = status.hardwareProfile?.specs.totalRamGb

  const handleFinishOnboarding = () => {
    const fastModel = installedModels.find((m) => m.includes("3b")) ?? "auto"
    const chosenModel =
      customModel.trim() || (selectedPreset === "fast" ? fastModel : "auto")

    updateSettings({
      localLlmModel: chosenModel,
      webSearchEnabled: privacyMode === "hybrid_rag",
      defaultAiMode: privacyMode === "strict_offline" ? "local" : "auto",
    })

    try {
      localStorage.setItem("motivo_onboarding_completed", "true")
      localStorage.setItem("motivo_privacy_mode", privacyMode)
      localStorage.setItem("motivo_model_package", selectedPreset)
      localStorage.setItem("motivo_local_model", chosenModel)
    } catch {
      // Ignore if localStorage is restricted
    }

    toast({
      title: "Thiết lập hoàn tất!",
      description: "Chào mừng bạn đến với Motivo.",
      tone: "success",
    })

    navigate("/hub", { replace: true })
  }

  return (
    <div className="min-h-screen bg-[#FAF8F5] pb-16 font-sans text-[#231F1D] antialiased selection:bg-[#F5D5BE] selection:text-[#231F1D]">
      {/* Top Header */}
      <header className="sticky top-0 z-40 border-b border-[#EAE2D9] bg-[#FAF8F5]/90 backdrop-blur-md">
        <div className="mx-auto flex h-15 max-w-4xl items-center justify-between px-5 sm:px-6">
          <Link to="/" className="group flex items-center gap-2">
            <PebbleBrandMark className="h-7 w-7" />
            <span className="text-[18px] font-extrabold tracking-tight text-[#231F1D]">
              motivo<span className="text-[#C8754B]">.</span>
            </span>
          </Link>

          <div className="flex items-center gap-4 text-xs">
            <button
              type="button"
              onClick={() => navigate("/hub", { replace: true })}
              className="inline-flex cursor-pointer items-center gap-1 font-semibold text-[#786F68] transition-colors hover:text-[#231F1D]"
            >
              <span>Bỏ qua</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>

            <div className="flex items-center gap-2 border-l border-[#EAE2D9] pl-3">
              <div className="flex h-7 w-7 items-center justify-center rounded-full bg-gradient-to-br from-[#DF8F64] to-[#B45D33] text-xs font-bold text-white">
                {userInitials}
              </div>
              <span className="hidden text-xs font-semibold text-[#231F1D] md:inline">
                {user?.name || "Khách"}
              </span>
            </div>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-4xl space-y-5 px-5 pt-7 pb-10 sm:px-6">
        {/* Welcome Banner */}
        <section className="relative overflow-hidden rounded-[26px] border border-[#EBE2D7] bg-gradient-to-br from-[#F7F1E9] via-[#FBF7F2] to-[#F4ECE1] p-6 shadow-[0_12px_36px_-18px_rgba(120,76,48,0.14)] sm:p-7">
          <div className="flex items-center gap-5">
            <PebbleMascot mood="wave" size="md" className="hidden shrink-0 sm:inline-flex" />
            <div className="space-y-1.5">
              <h1 className="text-2xl font-extrabold tracking-[-0.03em] text-[#231F1D] sm:text-3xl">
                Chào mừng,{" "}
                <span className="bg-gradient-to-r from-[#C8754B] via-[#D8824B] to-[#AD5127] bg-clip-text text-transparent">
                  {displayName}
                </span>
              </h1>
              <p className="max-w-xl text-sm leading-relaxed text-[#786F68]">
                Chọn nhanh 2 thiết lập đơn giản để bắt đầu dùng trợ lý tài liệu của bạn. Không cần kiến thức kỹ thuật.
              </p>
            </div>
          </div>
        </section>

        {/* Single Clean Readiness Bar (Real Status + Optional Tech Details) */}
        <section
          aria-label="Trạng thái sẵn sàng"
          className="rounded-2xl border border-[#EAE2D9] bg-white px-5 py-3.5 shadow-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <span
                className={cn(
                  "flex h-8 w-8 shrink-0 items-center justify-center rounded-full border",
                  isAiReady
                    ? "border-[#C1E4D1] bg-[#E9F7EF] text-[#266D4A]"
                    : "border-[#F5DCA2] bg-[#FEF6E0] text-[#9E6010]",
                )}
              >
                {isAiReady ? (
                  <Check className="h-4 w-4 stroke-[2.5]" />
                ) : (
                  <Info className="h-4 w-4" />
                )}
              </span>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-[#231F1D]">
                    {isAiReady ? "Sẵn sàng hoạt động" : "Chưa bật AI cục bộ"}
                  </span>
                  <span
                    className={cn(
                      "rounded-full border px-2 py-0.5 text-[11px] font-semibold",
                      isAiReady
                        ? "border-[#C1E4D1] bg-[#E9F7EF] text-[#266D4A]"
                        : "border-[#F5DCA2] bg-[#FEF6E0] text-[#9E6010]",
                    )}
                  >
                    {isAiReady ? "Đã kết nối" : "Tùy chọn"}
                  </span>
                </div>
                <p className="text-xs text-[#786F68]">
                  {isAiReady
                    ? `Trợ lý AI trên máy đã kết nối (${installedModels.length} mô hình sẵn sàng).`
                    : "Bạn vẫn có thể vào xem giao diện trước; bật Ollama sau để bắt đầu hỏi đáp."}
                </p>
              </div>
            </div>

            <button
              type="button"
              aria-expanded={showTechDetails}
              onClick={() => setShowTechDetails((prev) => !prev)}
              className="inline-flex cursor-pointer items-center gap-1 text-xs font-semibold text-[#786F68] transition-colors hover:text-[#231F1D]"
            >
              <span>Chi tiết kỹ thuật</span>
              {showTechDetails ? (
                <ChevronUp className="h-3.5 w-3.5" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5" />
              )}
            </button>
          </div>

          {showTechDetails ? (
            <div className="mt-3 grid grid-cols-1 gap-2.5 border-t border-[#EAE2D9]/70 pt-3 text-xs sm:grid-cols-3">
              <div className="rounded-xl bg-[#FAF8F5] px-3 py-2">
                <div className="text-[#786F68]">Dịch vụ AI cục bộ</div>
                <div className="mt-0.5 font-semibold text-[#231F1D]">
                  {status.ollamaRunning
                    ? "Ollama đang chạy"
                    : status.backendOnline
                      ? "Ollama chưa bật"
                      : "Backend ngoại tuyến"}
                </div>
              </div>
              <div className="rounded-xl bg-[#FAF8F5] px-3 py-2">
                <div className="text-[#786F68]">Bộ nhớ RAM</div>
                <div className="mt-0.5 font-semibold text-[#231F1D]">
                  {totalRamGb ? `${totalRamGb} GB` : "Chưa có dữ liệu"}
                </div>
              </div>
              <div className="rounded-xl bg-[#FAF8F5] px-3 py-2">
                <div className="text-[#786F68]">Mô hình phát hiện</div>
                <div className="mt-0.5 truncate font-semibold text-[#231F1D]">
                  {installedModels.length > 0 ? installedModels.join(", ") : "Chưa phát hiện"}
                </div>
              </div>
            </div>
          ) : null}
        </section>

        {/* STEP 1: Chọn cách trợ lý hoạt động */}
        <section className="space-y-4 rounded-3xl border border-[#EAE2D9] bg-white p-5 shadow-xs sm:p-6">
          <div className="flex items-center gap-3 border-b border-[#EAE2D9]/70 pb-3.5">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#C8754B] text-xs font-bold text-white">
              1
            </div>
            <div>
              <h2 className="text-base font-bold text-[#231F1D]">
                Chọn cách trợ lý hoạt động
              </h2>
              <p className="text-xs text-[#786F68]">
                Mặc định đã chọn sẵn mức phù hợp nhất — bạn có thể để nguyên.
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
            {/* Option A: Auto */}
            <button
              type="button"
              onClick={() => {
                setSelectedPreset("auto")
                setCustomModel("")
              }}
              className={cn(
                "flex cursor-pointer flex-col justify-between rounded-2xl border p-4 text-left transition-all duration-200",
                selectedPreset === "auto" && !customModel
                  ? "border-[#C8754B] bg-[#FDF7F3] ring-1 ring-[#C8754B] shadow-sm"
                  : "border-[#EAE2D9] bg-white hover:border-[#C8754B]/50 hover:bg-[#FDF7F3]",
              )}
            >
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="flex h-8 w-8 items-center justify-center rounded-xl border border-[#F2D2BE] bg-[#F9EBE2] text-[#B4623B]">
                      <Sparkles className="h-4 w-4" />
                    </span>
                    <span className="rounded-full border border-[#F2D2BE] bg-[#F9EBE2] px-2.5 py-0.5 text-[11px] font-semibold text-[#B4623B]">
                      Khuyên dùng
                    </span>
                  </div>
                  <div
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition-colors",
                      selectedPreset === "auto" && !customModel
                        ? "border-[#C8754B] bg-[#C8754B] text-white"
                        : "border-[#EAE2D9] bg-white",
                    )}
                  >
                    {selectedPreset === "auto" && !customModel ? (
                      <Check className="h-3 w-3 stroke-[3]" />
                    ) : null}
                  </div>
                </div>
                <div>
                  <h3 className="text-[15px] font-bold text-[#231F1D]">
                    Tự động tối ưu theo máy
                  </h3>
                  <p className="mt-1 text-xs leading-relaxed text-[#786F68]">
                    Motivo tự chọn cách chạy phù hợp nhất với máy tính của bạn. Không cần cài đặt thêm.
                  </p>
                </div>
              </div>
            </button>

            {/* Option B: Fast & Light */}
            <button
              type="button"
              onClick={() => {
                setSelectedPreset("fast")
                setCustomModel("")
              }}
              className={cn(
                "flex cursor-pointer flex-col justify-between rounded-2xl border p-4 text-left transition-all duration-200",
                selectedPreset === "fast" && !customModel
                  ? "border-[#C8754B] bg-[#FDF7F3] ring-1 ring-[#C8754B] shadow-sm"
                  : "border-[#EAE2D9] bg-white hover:border-[#C8754B]/50 hover:bg-[#FDF7F3]",
              )}
            >
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="flex h-8 w-8 items-center justify-center rounded-xl border border-[#EAE2D9] bg-[#F5F0EA] text-[#786F68]">
                      <Zap className="h-4 w-4" />
                    </span>
                    <span className="rounded-full border border-[#EAE2D9] bg-[#F5F0EA] px-2.5 py-0.5 text-[11px] font-semibold text-[#786F68]">
                      Máy văn phòng
                    </span>
                  </div>
                  <div
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition-colors",
                      selectedPreset === "fast" && !customModel
                        ? "border-[#C8754B] bg-[#C8754B] text-white"
                        : "border-[#EAE2D9] bg-white",
                    )}
                  >
                    {selectedPreset === "fast" && !customModel ? (
                      <Check className="h-3 w-3 stroke-[3]" />
                    ) : null}
                  </div>
                </div>
                <div>
                  <h3 className="text-[15px] font-bold text-[#231F1D]">
                    Ưu tiên nhanh &amp; nhẹ
                  </h3>
                  <p className="mt-1 text-xs leading-relaxed text-[#786F68]">
                    Phản hồi nhanh, tiết kiệm pin và bộ nhớ khi hỏi đáp hoặc tóm tắt nhanh.
                  </p>
                </div>
              </div>
            </button>
          </div>

          {installedModels.length > 0 ? (
            <div className="pt-1">
              <button
                type="button"
                aria-expanded={showAdvancedModels}
                onClick={() => setShowAdvancedModels((prev) => !prev)}
                className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-[#786F68] transition-colors hover:text-[#C8754B]"
              >
                <span>Tùy chọn nâng cao (chọn mô hình cụ thể)</span>
                {showAdvancedModels ? (
                  <ChevronUp className="h-3.5 w-3.5" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5" />
                )}
              </button>

              {showAdvancedModels ? (
                <div className="mt-2.5 flex flex-wrap gap-2 border-t border-[#EAE2D9]/60 pt-3">
                  {installedModels.map((model) => {
                    const active = customModel === model
                    return (
                      <button
                        key={model}
                        type="button"
                        onClick={() => setCustomModel(active ? "" : model)}
                        className={cn(
                          "cursor-pointer rounded-full border px-3 py-1.5 text-xs font-medium transition-colors",
                          active
                            ? "border-[#C8754B] bg-[#F9EBE2] text-[#B4623B]"
                            : "border-[#EAE2D9] bg-[#FAF8F5] text-[#231F1D] hover:border-[#C8754B]/60",
                        )}
                      >
                        {model}
                      </button>
                    )
                  })}
                </div>
              ) : null}
            </div>
          ) : null}
        </section>

        {/* STEP 2: AI được tìm thông tin ở đâu? */}
        <section className="space-y-4 rounded-3xl border border-[#EAE2D9] bg-white p-5 shadow-xs sm:p-6">
          <div className="flex items-center gap-3 border-b border-[#EAE2D9]/70 pb-3.5">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#C8754B] text-xs font-bold text-white">
              2
            </div>
            <div>
              <h2 className="text-base font-bold text-[#231F1D]">
                AI được tìm thông tin ở đâu?
              </h2>
              <p className="text-xs text-[#786F68]">
                Kiểm soát quyền riêng tư dữ liệu — đổi lại bất cứ lúc nào trong Cài đặt.
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
            {/* Option A: Local docs only */}
            <button
              type="button"
              onClick={() => setPrivacyMode("strict_offline")}
              className={cn(
                "flex cursor-pointer flex-col justify-between rounded-2xl border p-4 text-left transition-all duration-200",
                privacyMode === "strict_offline"
                  ? "border-[#C8754B] bg-[#FDF7F3] ring-1 ring-[#C8754B] shadow-sm"
                  : "border-[#EAE2D9] bg-white hover:border-[#C8754B]/50 hover:bg-[#FDF7F3]",
              )}
            >
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="flex h-8 w-8 items-center justify-center rounded-xl border border-[#F2D2BE] bg-[#F9EBE2] text-[#B4623B]">
                      <ShieldCheck className="h-4 w-4" />
                    </span>
                    <span className="rounded-full border border-[#F2D2BE] bg-[#F9EBE2] px-2.5 py-0.5 text-[11px] font-semibold text-[#B4623B]">
                      Khuyên dùng
                    </span>
                  </div>
                  <div
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition-colors",
                      privacyMode === "strict_offline"
                        ? "border-[#C8754B] bg-[#C8754B] text-white"
                        : "border-[#EAE2D9] bg-white",
                    )}
                  >
                    {privacyMode === "strict_offline" ? (
                      <Check className="h-3 w-3 stroke-[3]" />
                    ) : null}
                  </div>
                </div>
                <div>
                  <h3 className="text-[15px] font-bold text-[#231F1D]">
                    Chỉ đọc tài liệu của bạn
                  </h3>
                  <p className="mt-1 text-xs leading-relaxed text-[#786F68]">
                    Trợ lý chỉ trả lời dựa trên tài liệu bạn tải lên, không gửi câu hỏi ra Internet.
                  </p>
                </div>
              </div>
            </button>

            {/* Option B: Docs + Web */}
            <button
              type="button"
              onClick={() => setPrivacyMode("hybrid_rag")}
              className={cn(
                "flex cursor-pointer flex-col justify-between rounded-2xl border p-4 text-left transition-all duration-200",
                privacyMode === "hybrid_rag"
                  ? "border-[#C8754B] bg-[#FDF7F3] ring-1 ring-[#C8754B] shadow-sm"
                  : "border-[#EAE2D9] bg-white hover:border-[#C8754B]/50 hover:bg-[#FDF7F3]",
              )}
            >
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="flex h-8 w-8 items-center justify-center rounded-xl border border-[#EAE2D9] bg-[#F5F0EA] text-[#786F68]">
                      <Globe className="h-4 w-4" />
                    </span>
                    <span className="rounded-full border border-[#EAE2D9] bg-[#F5F0EA] px-2.5 py-0.5 text-[11px] font-semibold text-[#786F68]">
                      Mở rộng
                    </span>
                  </div>
                  <div
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition-colors",
                      privacyMode === "hybrid_rag"
                        ? "border-[#C8754B] bg-[#C8754B] text-white"
                        : "border-[#EAE2D9] bg-white",
                    )}
                  >
                    {privacyMode === "hybrid_rag" ? (
                      <Check className="h-3 w-3 stroke-[3]" />
                    ) : null}
                  </div>
                </div>
                <div>
                  <h3 className="text-[15px] font-bold text-[#231F1D]">
                    Kết hợp tài liệu &amp; Internet
                  </h3>
                  <p className="mt-1 text-xs leading-relaxed text-[#786F68]">
                    Ưu tiên tài liệu của bạn trước, có thể tìm thêm thông tin mới trên mạng khi cần.
                  </p>
                </div>
              </div>
            </button>
          </div>
        </section>

        {/* Bottom Actions Bar */}
        <section className="flex flex-col gap-3 rounded-2xl border border-[#EAE2D9] bg-white px-5 py-4 shadow-xs sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2 text-xs text-[#786F68]">
            <Info className="h-4 w-4 shrink-0 text-[#C8754B]" />
            <span>Bạn luôn có thể thay đổi lại trong mục Cài đặt bất cứ lúc nào.</span>
          </div>

          <button
            type="button"
            onClick={handleFinishOnboarding}
            className="inline-flex shrink-0 cursor-pointer items-center justify-center gap-2 rounded-full bg-[#231F1D] px-6 py-2.5 text-sm font-semibold text-[#FAF8F5] shadow-[0_8px_20px_-6px_rgba(35,31,29,0.35)] transition-all hover:-translate-y-0.5 hover:bg-[#C8754B] active:scale-95"
          >
            <span>Bắt đầu sử dụng Motivo</span>
            <ArrowRight className="h-4 w-4 text-[#F5D5BE]" />
          </button>
        </section>
      </main>
    </div>
  )
}
