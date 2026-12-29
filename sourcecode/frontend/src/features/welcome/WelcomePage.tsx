import { useState, type FormEvent } from "react"
import { Link, useNavigate } from "react-router-dom"
import {
  ArrowRight,
  BookOpen,
  Check,
  GraduationCap,
  Lock,
  MessageSquare,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react"
import { PebbleBrandMark, PebbleMascot } from "@/components/common/PebbleMascot"
import { ICON_TILE_THEMES } from "@/components/common/pebble-themes"

export function WelcomePage() {
  const navigate = useNavigate()
  const [heroPrompt, setHeroPrompt] = useState("")

  const handleHeroSubmit = (e: FormEvent) => {
    e.preventDefault()
    const q = heroPrompt.trim()
    if (q) {
      navigate(`/chat?q=${encodeURIComponent(q)}`)
    } else {
      navigate("/hub")
    }
  }

  return (
    <div className="min-h-screen bg-[#FAF8F5] font-sans text-[#231F1D] antialiased selection:bg-[#F5D5BE] selection:text-[#231F1D] scroll-smooth">
      {/* =====================================================================
          TOP NAVBAR — Exact Pebble Clean Warm Header
      ===================================================================== */}
      <header className="sticky top-0 z-50 border-b border-[#EAE2D9]/80 bg-[#FAF8F5]/90 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-5xl items-center justify-between gap-4 px-5 sm:px-8">
          {/* Brand */}
          <Link
            to="/"
            className="group flex items-center gap-2.5 rounded-full py-1 pr-2 focus:outline-none"
          >
            <PebbleBrandMark className="h-7 w-7" />
            <span className="text-[19px] font-extrabold tracking-[-0.03em] text-[#231F1D]">
              motivo<span className="text-[#C8754B]">.</span>
            </span>
          </Link>

          {/* Center Navigation */}
          <nav
            aria-label="Điều hướng chính"
            className="hidden items-center gap-7 text-[13px] font-medium text-[#786F68] md:flex"
          >
            <a
              href="#top"
              className="relative py-1 font-semibold text-[#231F1D] after:absolute after:inset-x-0 after:-bottom-0.5 after:h-[2px] after:rounded-full after:bg-[#231F1D]"
            >
              Trang chủ
            </a>
            <a href="#features" className="transition-colors hover:text-[#231F1D]">
              Tính năng
            </a>
            <a href="#modes" className="transition-colors hover:text-[#231F1D]">
              Chế độ
            </a>
            <a href="#about" className="transition-colors hover:text-[#231F1D]">
              Giới thiệu
            </a>
          </nav>

          {/* Right CTAs */}
          <div className="flex items-center gap-3">
            <Link
              to="/login"
              className="rounded-full px-3 py-1.5 text-[13px] font-semibold text-[#6E655F] transition-colors hover:text-[#231F1D]"
            >
              Đăng nhập
            </Link>
            <Link
              to="/hub"
              className="inline-flex h-9 items-center gap-1.5 rounded-full bg-[#231F1D] px-4 text-[13px] font-semibold text-[#FAF8F5] shadow-[0_4px_14px_-4px_rgba(35,31,29,0.35)] transition-all duration-200 hover:-translate-y-0.5 hover:bg-[#C8754B] active:scale-95"
            >
              <span>Bắt đầu ngay</span>
            </Link>
          </div>
        </div>
      </header>

      <main id="top" className="mx-auto max-w-5xl px-5 sm:px-8">
        {/* =====================================================================
            HERO SECTION — Pebble Asymmetric 2-Column + Interactive Ask Pill
        ===================================================================== */}
        <section className="relative py-12 sm:py-16 lg:py-20">
          {/* Warm organic sand blob behind mascot */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute top-4 right-[-6%] -z-0 h-[310px] w-[360px] rounded-[58%_42%_52%_48%/48%_56%_44%_52%] bg-[#F2EBE2]/80 blur-[1px] sm:h-[360px] sm:w-[440px]"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -bottom-4 left-1/3 -z-0 h-44 w-44 rounded-full bg-[#F9E6D8]/55 blur-3xl"
          />

          <div className="relative z-10 grid grid-cols-1 items-center gap-10 lg:grid-cols-12 lg:gap-6">
            {/* Left copy & interactive prompt input */}
            <div className="space-y-6 lg:col-span-7">
              <div className="inline-flex items-center gap-2 rounded-full border border-[#EAE0D5] bg-white/90 px-3 py-1.5 text-xs font-semibold text-[#6E655F] shadow-[0_2px_8px_rgba(35,31,29,0.04)]">
                <span className="relative flex h-2 w-2">
                  <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#439A6F] opacity-70" />
                  <span className="relative inline-flex h-2 w-2 rounded-full bg-[#2F855A]" />
                </span>
                <span>Local AI · Bảo mật 100% trên thiết bị</span>
              </div>

              <h1 className="text-[40px] leading-[1.08] font-extrabold tracking-[-0.035em] text-[#231F1D] sm:text-[52px] lg:text-[58px]">
                Hỏi nhẹ nhàng,
                <br />
                hiểu sâu sắc<span className="text-[#C8754B]">.</span>
              </h1>

              <p className="max-w-md text-[15px] leading-[1.68] text-[#786F68] sm:text-[16px]">
                Motivo là trợ lý AI cá nhân cho mọi tài liệu, câu hỏi và ý tưởng mỗi ngày — chạy Hybrid RAG &amp; Local LLM siêu mượt.
              </p>

              {/* Signature Pebble Floating Pill Input */}
              <form
                onSubmit={handleHeroSubmit}
                className="group flex max-w-md items-center gap-2.5 rounded-full border border-[#E7DED3] bg-white py-1.5 pr-1.5 pl-4 shadow-[0_10px_28px_-12px_rgba(35,31,29,0.12)] transition-all duration-200 focus-within:border-[#C8754B] focus-within:ring-4 focus-within:ring-[#C8754B]/12 hover:border-[#D7C8B8]"
              >
                <Sparkles className="h-4 w-4 shrink-0 text-[#C8754B] transition-transform duration-300 group-focus-within:rotate-12 group-focus-within:scale-110" />
                <input
                  type="text"
                  value={heroPrompt}
                  onChange={(e) => setHeroPrompt(e.target.value)}
                  placeholder="Hỏi Motivo bất cứ điều gì..."
                  aria-label="Hỏi Motivo bất cứ điều gì"
                  className="w-full border-none bg-transparent text-sm text-[#231F1D] placeholder-[#9B9189] outline-none focus:ring-0"
                />
                <button
                  type="submit"
                  aria-label="Bắt đầu hỏi đáp"
                  className="flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full bg-[#231F1D] text-white transition-all duration-200 hover:scale-105 hover:bg-[#C8754B] active:scale-95"
                >
                  <ArrowRight className="h-4 w-4" />
                </button>
              </form>

              {/* Colorful playful capability chips */}
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-[#FDF0E7] px-3 py-1 text-xs font-semibold text-[#A8522A]">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#C8754B]" />
                  Trích dẫn từng đoạn
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-full bg-[#E9F7EF] px-3 py-1 text-xs font-semibold text-[#266D4A]">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#3C9267]" />
                  Ollama &amp; Qdrant nội bộ
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-full bg-[#EDF5FD] px-3 py-1 text-xs font-semibold text-[#295A91]">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#437FC2]" />
                  Flashcard · Quiz · Mindmap
                </span>
              </div>
            </div>

            {/* Right expressive clay mascot */}
            <div className="group flex items-center justify-center lg:col-span-5 lg:justify-end">
              <PebbleMascot mood="happy" size="xl" />
            </div>
          </div>
        </section>

        {/* =====================================================================
            3 FEATURE CARDS — Exact Pebble Warm Sand Cards + Expressive Mascots
        ===================================================================== */}
        <section id="features" className="pb-10 sm:pb-12">
          <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
            {[
              {
                mood: "curious" as const,
                title: "Hỏi đáp từ tài liệu",
                desc: "Câu trả lời rõ ràng, chính xác trong vài giây kèm nguồn trích dẫn đối chiếu trực tiếp.",
                to: "/chat",
                icon: MessageSquare,
                tile: ICON_TILE_THEMES[0],
              },
              {
                mood: "serene" as const,
                title: "Hoàn thành việc dễ dàng",
                desc: "Tóm tắt bài giảng, tạo Flashcards, Quiz trắc nghiệm và kế hoạch học tập nhẹ nhàng.",
                to: "/study",
                icon: GraduationCap,
                tile: ICON_TILE_THEMES[1],
              },
              {
                mood: "wink" as const,
                title: "Khám phá ý tưởng mới",
                desc: "Quản lý nhiều không gian tri thức tách biệt với Hybrid RAG thông minh và tìm kiếm ngữ nghĩa.",
                to: "/hub",
                icon: BookOpen,
                tile: ICON_TILE_THEMES[2],
              },
            ].map((card) => (
              <Link
                key={card.title}
                to={card.to}
                className="group relative flex flex-col justify-between overflow-hidden rounded-[24px] border border-[#EBE3D9] bg-[#F5F0EA]/85 p-6 transition-all duration-300 hover:-translate-y-1.5 hover:border-[#DFC6B4] hover:bg-white hover:shadow-[0_20px_40px_-18px_rgba(160,82,45,0.2)]"
              >
                {/* Illustration area with subtle organic blob & colorful corner icon badge */}
                <div>
                  <div className="relative mb-5 flex h-36 items-center justify-center rounded-2xl bg-[#EFE8DF]/75 transition-colors duration-300 group-hover:bg-[#FAF5EF]">
                    <div
                      aria-hidden="true"
                      className="h-24 w-32 rounded-[60%_40%_55%_45%/50%_60%_40%_50%] bg-[#E6DDD1]/75 transition-transform duration-300 group-hover:scale-105"
                    />
                    <div className="absolute inset-0 flex items-center justify-center">
                      <PebbleMascot mood={card.mood} size="md" animate={false} />
                    </div>
                    {/* Playful colorful floating mini icon badge */}
                    <span
                      className={`pebble-icon-tile absolute top-3 left-3 flex h-8 w-8 items-center justify-center rounded-xl ring-1 ${card.tile.bg} ${card.tile.text} ${card.tile.ring}`}
                    >
                      <card.icon className="h-4 w-4" />
                    </span>
                  </div>

                  <h3 className="text-[17px] font-bold tracking-[-0.015em] text-[#231F1D] transition-colors group-hover:text-[#B4623B]">
                    {card.title}
                  </h3>
                  <p className="mt-2 text-[13.5px] leading-[1.62] text-[#786F68]">
                    {card.desc}
                  </p>
                </div>

                {/* Circular Pebble arrow button */}
                <div className="mt-5 flex items-center justify-between">
                  <span className="flex h-8 w-8 items-center justify-center rounded-full border border-[#DDD3C7] bg-white/80 text-[#231F1D] transition-all duration-200 group-hover:translate-x-1 group-hover:border-[#231F1D] group-hover:bg-[#231F1D] group-hover:text-white">
                    <ArrowRight className="h-3.5 w-3.5" />
                  </span>
                </div>
              </Link>
            ))}
          </div>
        </section>

        {/* =====================================================================
            DARK ESPRESSO TESTIMONIAL / HIGHLIGHT BANNER — Exact Pebble Centerpiece
        ===================================================================== */}
        <section className="pb-14 sm:pb-16">
          <div className="group relative overflow-hidden rounded-[28px] bg-[#231F1D] px-7 py-9 text-[#FAF8F5] shadow-[0_24px_50px_-22px_rgba(35,31,29,0.45)] sm:px-12 sm:py-11">
            {/* Subtle dark warm organic shapes */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute -right-10 -bottom-16 h-72 w-72 rounded-full bg-[#352E2A]/85 blur-2xl"
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute top-0 left-1/2 h-40 w-40 rounded-full bg-[#C8754B]/12 blur-3xl"
            />

            <div className="relative z-10 grid grid-cols-1 items-center gap-8 md:grid-cols-12">
              <div className="space-y-6 md:col-span-7">
                <blockquote className="text-[22px] leading-[1.35] font-semibold tracking-[-0.02em] text-[#FAF8F5] sm:text-[26px]">
                  “Motivo giống như một người bạn học tinh tế, luôn nhớ từng trang tài liệu và luôn ở đây khi mình cần.”
                </blockquote>

                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="flex items-center gap-3">
                    <div className="flex h-10 w-10 items-center justify-center rounded-full bg-gradient-to-br from-[#E69E76] to-[#B4623B] text-xs font-bold text-white ring-2 ring-white/15">
                      MA
                    </div>
                    <div>
                      <div className="text-[13.5px] font-semibold text-[#FAF8F5]">Minh Anh</div>
                      <div className="text-xs text-[#A89E96]">Người dùng sớm · Sinh viên nghiên cứu</div>
                    </div>
                  </div>

                  {/* Subtle colorful trust tags */}
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-white/12 bg-white/6 px-3 py-1 text-xs font-medium text-[#E9DFD6]">
                      <ShieldCheck className="h-3.5 w-3.5 text-[#5BBF8A]" />
                      100% Offline
                    </span>
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-white/12 bg-white/6 px-3 py-1 text-xs font-medium text-[#E9DFD6]">
                      <Lock className="h-3.5 w-3.5 text-[#E8B058]" />
                      AES-256
                    </span>
                  </div>
                </div>
              </div>

              <div className="flex items-center justify-center md:col-span-5 md:justify-end">
                <PebbleMascot mood="cozy" size="lg" />
              </div>
            </div>
          </div>
        </section>

        {/* =====================================================================
            TRANSPARENT 3-COLUMN MODES / PLANS — Exact Pebble Pricing Section
        ===================================================================== */}
        <section id="modes" className="py-6 sm:py-10">
          <div className="mx-auto mb-10 max-w-xl text-center">
            <h2 className="text-[28px] leading-tight font-extrabold tracking-[-0.03em] text-[#231F1D] sm:text-[34px]">
              Đơn giản, minh bạch, dễ bắt đầu
            </h2>
            <p className="mt-2.5 text-[14.5px] text-[#786F68]">
              Chọn chế độ vận hành phù hợp với cấu hình máy và nhu cầu học tập của bạn. Đổi linh hoạt bất cứ lúc nào.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
            {/* Tier 1: Local Free */}
            <div className="flex flex-col justify-between rounded-[22px] border border-[#E8DFD5] bg-white p-6 shadow-[0_4px_20px_-10px_rgba(35,31,29,0.06)] transition-all duration-200 hover:-translate-y-1 hover:border-[#D7C7B8]">
              <div>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-bold text-[#231F1D]">Strict Offline</span>
                  <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#E9F7EF] text-[#2F855A]">
                    <Lock className="h-3.5 w-3.5" />
                  </span>
                </div>
                <div className="mt-3 flex items-baseline gap-1">
                  <span className="text-[32px] font-extrabold tracking-tight text-[#231F1D]">0đ</span>
                  <span className="text-xs font-medium text-[#786F68]">/ cục bộ mãi mãi</span>
                </div>
                <ul className="mt-6 space-y-3 text-[13px] text-[#5C544E]">
                  {[
                    "Chạy 100% nội bộ qua Ollama",
                    "Không giới hạn Workspace & tài liệu",
                    "Trích dẫn nguồn (Citation) trực quan",
                  ].map((item) => (
                    <li key={item} className="flex items-center gap-2.5">
                      <Check className="h-4 w-4 shrink-0 text-[#2F855A]" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <Link
                to="/hub"
                className="mt-7 inline-flex h-10 w-full items-center justify-center rounded-full border border-[#DDD3C7] bg-white text-[13px] font-semibold text-[#231F1D] transition-all hover:border-[#231F1D] hover:bg-[#FAF8F5]"
              >
                Bắt đầu ngay
              </Link>
            </div>

            {/* Tier 2: Highlighted Peach-Bordered Recommended Card */}
            <div className="relative flex flex-col justify-between rounded-[22px] border-2 border-[#E3A988] bg-gradient-to-b from-[#FFFBF8] to-white p-6 shadow-[0_16px_38px_-16px_rgba(200,117,75,0.22)] transition-all duration-200 hover:-translate-y-1">
              <span className="absolute -top-3 left-1/2 -translate-x-1/2 rounded-full bg-[#FBE5D4] px-3 py-0.5 text-[11px] font-bold text-[#A8522A] shadow-2xs">
                Phổ biến nhất
              </span>

              <div>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-bold text-[#231F1D]">Hybrid RAG</span>
                  <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#FDF0E7] text-[#C8754B]">
                    <Sparkles className="h-3.5 w-3.5" />
                  </span>
                </div>
                <div className="mt-3 flex items-baseline gap-1">
                  <span className="text-[32px] font-extrabold tracking-tight text-[#231F1D]">AI Router</span>
                  <span className="text-xs font-medium text-[#786F68]">/ thông minh</span>
                </div>
                <ul className="mt-6 space-y-3 text-[13px] text-[#5C544E]">
                  {[
                    "Ưu tiên dữ liệu máy + Web Search",
                    "Trọn bộ Flashcards, Quiz, Mindmap",
                    "Chuyển nhanh Llama 3, Qwen, DeepSeek",
                  ].map((item) => (
                    <li key={item} className="flex items-center gap-2.5">
                      <Check className="h-4 w-4 shrink-0 text-[#C8754B]" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <Link
                to="/onboarding"
                className="mt-7 inline-flex h-10 w-full items-center justify-center rounded-full bg-[#231F1D] text-[13px] font-semibold text-[#FAF8F5] shadow-sm transition-all hover:bg-[#C8754B]"
              >
                Thiết lập ngay
              </Link>
            </div>

            {/* Tier 3: Research Studio */}
            <div className="flex flex-col justify-between rounded-[22px] border border-[#E8DFD5] bg-white p-6 shadow-[0_4px_20px_-10px_rgba(35,31,29,0.06)] transition-all duration-200 hover:-translate-y-1 hover:border-[#D7C7B8]">
              <div>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-bold text-[#231F1D]">Nghiên cứu sâu</span>
                  <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#EDF5FD] text-[#2E65A3]">
                    <Zap className="h-3.5 w-3.5" />
                  </span>
                </div>
                <div className="mt-3 flex items-baseline gap-1">
                  <span className="text-[32px] font-extrabold tracking-tight text-[#231F1D]">Qdrant</span>
                  <span className="text-xs font-medium text-[#786F68]">/ &lt;18ms vector</span>
                </div>
                <ul className="mt-6 space-y-3 text-[13px] text-[#5C544E]">
                  {[
                    "BM25 + Vector + BGE-Reranker",
                    "Hỗ trợ PDF, DOCX, PPTX, Excel",
                    "Xuất ghi chú & tóm tắt đa định dạng",
                  ].map((item) => (
                    <li key={item} className="flex items-center gap-2.5">
                      <Check className="h-4 w-4 shrink-0 text-[#2E65A3]" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <Link
                to="/hub"
                className="mt-7 inline-flex h-10 w-full items-center justify-center rounded-full border border-[#DDD3C7] bg-white text-[13px] font-semibold text-[#231F1D] transition-all hover:border-[#231F1D] hover:bg-[#FAF8F5]"
              >
                Mở Workspace Hub
              </Link>
            </div>
          </div>
        </section>

        {/* =====================================================================
            BOTTOM WARM SAND CTA BANNER — Exact Pebble Waving Mascot Footer Card
        ===================================================================== */}
        <section id="about" className="pt-10 pb-14 sm:pt-12 sm:pb-16">
          <div className="group relative overflow-hidden rounded-[28px] border border-[#EBE2D7] bg-[#F5EFE8] px-7 py-9 sm:px-12 sm:py-11">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute -right-12 -bottom-12 h-64 w-72 rounded-[60%_40%_50%_50%/50%_55%_45%_50%] bg-[#ECE2D6]/90"
            />
            <div className="relative z-10 grid grid-cols-1 items-center gap-8 md:grid-cols-12">
              <div className="space-y-4 md:col-span-7">
                <h2 className="text-[28px] leading-tight font-extrabold tracking-[-0.03em] text-[#231F1D] sm:text-[34px]">
                  Sẵn sàng bắt đầu chưa?
                </h2>
                <p className="max-w-md text-[14.5px] leading-relaxed text-[#786F68]">
                  Tạo không gian tri thức cá nhân đầu tiên của bạn và trải nghiệm hỏi đáp AI thông minh hoàn toàn riêng tư cùng Motivo.
                </p>
                <div className="pt-1 flex flex-wrap items-center gap-3">
                  <Link
                    to="/hub"
                    className="inline-flex h-10 items-center gap-2 rounded-full bg-[#231F1D] px-6 text-[13px] font-semibold text-[#FAF8F5] shadow-[0_8px_20px_-6px_rgba(35,31,29,0.35)] transition-all duration-200 hover:-translate-y-0.5 hover:bg-[#C8754B]"
                  >
                    <span>Bắt đầu ngay</span>
                    <ArrowRight className="h-4 w-4" />
                  </Link>
                  <Link
                    to="/login"
                    className="inline-flex h-10 items-center rounded-full border border-[#DDD3C7] bg-white/80 px-5 text-[13px] font-semibold text-[#231F1D] transition-colors hover:border-[#231F1D] hover:bg-white"
                  >
                    Đăng nhập tài khoản
                  </Link>
                </div>
              </div>

              <div className="flex items-center justify-center md:col-span-5 md:justify-end">
                <PebbleMascot mood="wave" size="lg" />
              </div>
            </div>
          </div>
        </section>
      </main>

      {/* =====================================================================
          MINIMAL PEBBLE FOOTER
      ===================================================================== */}
      <footer className="border-t border-[#EAE2D9] bg-[#FAF8F5] py-7">
        <div className="mx-auto flex max-w-5xl flex-col items-center justify-between gap-4 px-5 text-xs text-[#786F68] sm:flex-row sm:px-8">
          <div className="flex items-center gap-2">
            <PebbleBrandMark className="h-5 w-5" />
            <span className="text-sm font-bold text-[#231F1D]">
              motivo<span className="text-[#C8754B]">.</span>
            </span>
          </div>

          <div className="flex flex-wrap items-center justify-center gap-6 font-medium">
            <a href="#top" className="transition-colors hover:text-[#231F1D]">
              Trang chủ
            </a>
            <a href="#features" className="transition-colors hover:text-[#231F1D]">
              Tính năng
            </a>
            <a href="#modes" className="transition-colors hover:text-[#231F1D]">
              Chế độ
            </a>
            <Link to="/hub" className="transition-colors hover:text-[#231F1D]">
              Workspace Hub
            </Link>
          </div>

          <div className="flex items-center gap-2 text-[#8E847C]">
            <span className="h-2 w-2 rounded-full bg-[#3C9267]" />
            <span>Local AI Ready · © 2026 Motivo</span>
          </div>
        </div>
      </footer>
    </div>
  )
}
