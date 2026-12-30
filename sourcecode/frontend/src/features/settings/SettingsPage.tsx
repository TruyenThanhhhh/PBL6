import { useEffect, useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import {
  Bot,
  ChevronDown,
  ChevronUp,
  Cloud,
  Eye,
  EyeOff,
  Info,
  KeyRound,
  Moon,
  RefreshCw,
  RotateCcw,
  Shield,
  Sliders,
  Sun,
  User,
} from "lucide-react"
import { PageHeader } from "@/components/common/PageHeader"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { FormField, Input } from "@/components/ui/input"
import { Select, SelectDropdown, type SelectDropdownOption } from "@/components/ui/select"
import { useAuthSession } from "@/hooks/useAuthSession"
import {
  fetchCloudConfigApi,
  fetchSystemStatus,
  updateCloudConfigApi,
  type CloudByokProvider,
} from "@/services/api"
import { changePassword, clearSession, logout, updateProfile } from "@/services/auth-service"
import { useAppStore } from "@/store/app-store"
import { cn } from "@/utils/cn"

type SettingsSection = "account" | "ai" | "privacy" | "system"

const SECTIONS: { id: SettingsSection; label: string; icon: typeof User }[] = [
  { id: "account", label: "Tài khoản", icon: User },
  { id: "ai", label: "Mô hình AI", icon: Bot },
  { id: "privacy", label: "Quyền riêng tư & Dữ liệu", icon: Shield },
  { id: "system", label: "Giao diện & Hệ thống", icon: Sliders },
]

function resolveSection(raw: string | null): SettingsSection {
  if (raw === "account" || raw === "ai" || raw === "privacy" || raw === "system") {
    return raw
  }
  // Tương thích ngược với các query param cũ
  if (raw === "models") return "ai"
  if (raw === "storage") return "privacy"
  if (raw === "status" || raw === "appearance" || raw === "general") return "system"
  return "account"
}

export function SettingsPage() {
  const navigate = useNavigate()
  const { user, authenticated } = useAuthSession()
  const [searchParams, setSearchParams] = useSearchParams()
  const activeSection = resolveSection(searchParams.get("section"))

  const setSection = (id: SettingsSection) => {
    setSearchParams({ section: id })
  }

  // Profile state
  const [firstName, setFirstName] = useState(user?.first_name ?? "")
  const [lastName, setLastName] = useState(user?.last_name ?? "")
  const [phone, setPhone] = useState(user?.phone ?? "")
  const [organization, setOrganization] = useState(user?.organization ?? "")
  const [roleTitle, setRoleTitle] = useState(user?.role_title || "Sinh viên")
  const [savingProfile, setSavingProfile] = useState(false)

  // Password state
  const [currentPassword, setCurrentPassword] = useState("")
  const [newPassword, setNewPassword] = useState("")
  const [confirmNewPassword, setConfirmNewPassword] = useState("")
  const [showCurrentPwd, setShowCurrentPwd] = useState(false)
  const [showNewPwd, setShowNewPwd] = useState(false)
  const [showConfirmPwd, setShowConfirmPwd] = useState(false)
  const [savingPassword, setSavingPassword] = useState(false)

  // Sync user fields without calling setState in useEffect
  const [prevUser, setPrevUser] = useState(user)
  if (user !== prevUser) {
    setPrevUser(user)
    if (user) {
      setFirstName(user.first_name ?? "")
      setLastName(user.last_name ?? "")
      setPhone(user.phone ?? "")
      setOrganization(user.organization ?? "")
      setRoleTitle(user.role_title || "Sinh viên")
    }
  }

  const theme = useAppStore((s) => s.theme)
  const setTheme = useAppStore((s) => s.setTheme)
  const webSearchEnabled = useAppStore((s) => s.webSearchEnabled)
  const confirmBeforeExternal = useAppStore((s) => s.confirmBeforeExternal)
  const localLlmModel = useAppStore((s) => s.localLlmModel)
  const updateSettings = useAppStore((s) => s.updateSettings)
  const setStatus = useAppStore((s) => s.setStatus)
  const currentStatus = useAppStore((s) => s.status)
  const documents = useAppStore((s) => s.documents)
  const conversations = useAppStore((s) => s.conversations)
  const notes = useAppStore((s) => s.notes)
  const toast = useAppStore((s) => s.toast)

  const [cloudExpandedOverride, setCloudExpandedOverride] = useState<boolean | null>(null)
  const [checking, setChecking] = useState(false)

  // BYOK Cloud API configuration state (Local-First default)
  const [cloudProvider, setCloudProvider] = useState<CloudByokProvider>("gemini")
  const [cloudModel, setCloudModel] = useState("gemini-2.5-flash")
  const [cloudBaseUrl, setCloudBaseUrl] = useState("")
  const [savedCloudProvider, setSavedCloudProvider] = useState<CloudByokProvider>("gemini")
  const [savedCloudBaseUrl, setSavedCloudBaseUrl] = useState("")
  const [cloudApiKeyInput, setCloudApiKeyInput] = useState("")
  const [cloudEnabled, setCloudEnabled] = useState(false)
  const [cloudHasApiKey, setCloudHasApiKey] = useState(false)
  const [cloudMaskedKey, setCloudMaskedKey] = useState("")
  const [showCloudApiKey, setShowCloudApiKey] = useState(false)
  const [savingCloudConfig, setSavingCloudConfig] = useState(false)

  useEffect(() => {
    if (activeSection !== "ai" || !authenticated) return
    let cancelled = false
    const loadConfig = async () => {
      try {
        const cfg = await fetchCloudConfigApi()
        if (cancelled) return
        setCloudProvider(cfg.provider)
        setCloudModel(cfg.model)
        setCloudBaseUrl(cfg.base_url || "")
        setSavedCloudProvider(cfg.provider)
        setSavedCloudBaseUrl(cfg.base_url || "")
        setCloudEnabled(cfg.enabled)
        setCloudHasApiKey(cfg.has_api_key)
        setCloudMaskedKey(cfg.masked_api_key || "")
      } catch {
        // Bỏ qua khi backend offline để giữ Local-First UI không bị gián đoạn
      }
    }
    void loadConfig()
    return () => {
      cancelled = true
    }
  }, [activeSection, authenticated])

  const normalizedDraftBaseUrl =
    cloudProvider === "openai" ? cloudBaseUrl.trim().replace(/\/+$/, "") : ""
  const endpointChanged =
    cloudProvider !== savedCloudProvider ||
    (cloudProvider === "openai" && normalizedDraftBaseUrl !== savedCloudBaseUrl)

  const handleCloudProviderChange = (nextProvider: CloudByokProvider) => {
    setCloudProvider(nextProvider)
    if (nextProvider === "gemini" && (!cloudModel || cloudModel === "gpt-4o-mini")) {
      setCloudModel("gemini-2.5-flash")
    } else if (nextProvider === "openai" && (!cloudModel || cloudModel === "gemini-2.5-flash")) {
      setCloudModel("gpt-4o-mini")
    }
  }

  const handleSaveCloudConfig = async (e: React.FormEvent) => {
    e.preventDefault()
    const trimmedModel = cloudModel.trim()
    if (!trimmedModel) {
      toast({ title: "Vui lòng nhập tên model Cloud", tone: "error" })
      return
    }
    const trimmedKey = cloudApiKeyInput.trim()
    if (endpointChanged && !trimmedKey && cloudEnabled) {
      toast({
        title: "Cần nhập API Key mới",
        description:
          "Bạn đã thay đổi nhà cung cấp hoặc địa chỉ API. Vui lòng nhập API Key mới cho cấu hình này.",
        tone: "error",
      })
      return
    }
    if (cloudEnabled && !trimmedKey && !cloudHasApiKey) {
      toast({
        title: "Chưa có API Key",
        description: "Vui lòng nhập API Key trước khi bật chế độ Hybrid Cloud.",
        tone: "error",
      })
      return
    }
    setSavingCloudConfig(true)
    try {
      const updated = await updateCloudConfigApi({
        provider: cloudProvider,
        model: trimmedModel,
        api_key: trimmedKey ? trimmedKey : undefined,
        base_url: cloudProvider === "openai" ? normalizedDraftBaseUrl : "",
        enabled: cloudEnabled,
      })
      setCloudProvider(updated.provider)
      setCloudModel(updated.model)
      setCloudBaseUrl(updated.base_url || "")
      setSavedCloudProvider(updated.provider)
      setSavedCloudBaseUrl(updated.base_url || "")
      setCloudEnabled(updated.enabled)
      setCloudHasApiKey(updated.has_api_key)
      setCloudMaskedKey(updated.masked_api_key || "")
      setCloudApiKeyInput("")
      toast({
        title: updated.enabled
          ? `Đã bật Hybrid Cloud (${updated.provider === "gemini" ? "Gemini" : "OpenAI-compatible"})`
          : "Đã lưu cấu hình Cloud (ưu tiên chạy cục bộ)",
        description: updated.enabled
          ? `Model đang dùng: ${updated.model}`
          : "Hệ thống tiếp tục ưu tiên thực thi cục bộ qua Ollama.",
        tone: "success",
      })
    } catch (err) {
      toast({
        title: "Không thể lưu cấu hình Cloud API",
        description: err instanceof Error ? err.message : "Kiểm tra kết nối máy chủ",
        tone: "error",
      })
    } finally {
      setSavingCloudConfig(false)
    }
  }

  const handleClearCloudKey = async () => {
    setSavingCloudConfig(true)
    try {
      const updated = await updateCloudConfigApi({
        provider: cloudProvider,
        model: cloudModel.trim() || (cloudProvider === "gemini" ? "gemini-2.5-flash" : "gpt-4o-mini"),
        api_key: "",
        base_url: cloudProvider === "openai" ? cloudBaseUrl.trim() : "",
        enabled: false,
      })
      setCloudEnabled(updated.enabled)
      setCloudHasApiKey(updated.has_api_key)
      setCloudMaskedKey("")
      setCloudApiKeyInput("")
      toast({
        title: "Đã xóa API Key Cloud",
        description: "Hệ thống đã chuyển về chế độ chạy cục bộ mặc định.",
        tone: "success",
      })
    } catch (err) {
      toast({
        title: "Không thể xóa API Key",
        description: err instanceof Error ? err.message : "Lỗi kết nối",
        tone: "error",
      })
    } finally {
      setSavingCloudConfig(false)
    }
  }

  const readyDocs = documents.filter((d) => d.status === "ready").length
  const failedDocs = documents.filter((d) => d.status === "failed").length

  const checkBackend = async () => {
    setChecking(true)
    try {
      const s = await fetchSystemStatus()
      setStatus(s)
      toast({
        title: s.backendOnline ? "Đã kết nối máy chủ" : "Đang ở chế độ dùng thử",
        description: s.message,
        tone: s.backendOnline ? "success" : "warning",
      })
    } catch {
      setStatus({
        ...currentStatus,
        backendOnline: false,
        usingMock: true,
        message: "Không thể kết nối đến máy chủ backend.",
      })
      toast({ title: "Không kết nối được máy chủ", tone: "error" })
    } finally {
      setChecking(false)
    }
  }

  const installedModels = currentStatus.ollamaModels ?? []
  const selectedModelValue = !localLlmModel || localLlmModel === "auto" ? "auto" : localLlmModel
  const hasCustomModelOption =
    selectedModelValue !== "auto" && !installedModels.includes(selectedModelValue)

  const localModelOptions: SelectDropdownOption[] = [
    { value: "auto", label: "Tự động (Khuyên dùng)" },
    ...installedModels.map((model) => ({ value: model, label: model })),
    ...(hasCustomModelOption ? [{ value: selectedModelValue, label: selectedModelValue }] : []),
  ]

  const isOllamaReady = Boolean(currentStatus.backendOnline && currentStatus.ollamaRunning)
  const isCloudExpanded = cloudExpandedOverride ?? cloudEnabled

  const profileDirty = Boolean(
    user &&
      (firstName !== (user.first_name ?? "") ||
        lastName !== (user.last_name ?? "") ||
        phone !== (user.phone ?? "") ||
        organization !== (user.organization ?? "") ||
        roleTitle !== (user.role_title || "Sinh viên")),
  )

  const resetProfileDraft = () => {
    setFirstName(user?.first_name ?? "")
    setLastName(user?.last_name ?? "")
    setPhone(user?.phone ?? "")
    setOrganization(user?.organization ?? "")
    setRoleTitle(user?.role_title || "Sinh viên")
  }

  const hasPasswordDraft = Boolean(currentPassword || newPassword || confirmNewPassword)

  const isPrivacyDefault = !webSearchEnabled && confirmBeforeExternal

  const handleResetPrivacyDefaults = () => {
    updateSettings({ webSearchEnabled: false, confirmBeforeExternal: true })
    toast({
      title: "Đã khôi phục quyền riêng tư mặc định an toàn",
      description: "Tắt tìm kiếm Web và bật cảnh báo khi có truy vấn gửi ra bên ngoài.",
      tone: "success",
    })
  }

  return (
    <div className="mx-auto max-w-[1040px] px-4 py-8 md:px-8">
      <PageHeader
        title="Cài đặt"
        description="Quản lý tài khoản, mô hình AI, quyền riêng tư và giao diện Motivo."
      />

      <div className="flex flex-col gap-6 md:flex-row md:items-start">
        {/* Thanh điều hướng 4 mục gọn gàng */}
        <aside className="w-full shrink-0 md:w-56">
          <nav
            aria-label="Danh mục cài đặt"
            className="flex flex-wrap gap-1.5 md:flex-col md:flex-nowrap md:gap-1"
          >
            {SECTIONS.map((sec) => {
              const Icon = sec.icon
              const isActive = activeSection === sec.id
              return (
                <button
                  key={sec.id}
                  type="button"
                  onClick={() => setSection(sec.id)}
                  className={cn(
                    "flex shrink-0 cursor-pointer items-center gap-2.5 rounded-xl border px-3 py-2 text-left text-[13px] transition-colors",
                    isActive
                      ? "border-brand/25 bg-bg-active font-semibold text-ink"
                      : "border-transparent font-medium text-muted hover:bg-bg-hover hover:text-ink",
                  )}
                >
                  <Icon
                    className={cn("h-4 w-4 shrink-0", isActive ? "text-brand" : "text-muted")}
                  />
                  <span>{sec.label}</span>
                </button>
              )
            })}
          </nav>
        </aside>

        {/* Nội dung chính */}
        <div className="min-w-0 flex-1 rounded-2xl border border-line bg-bg p-5 shadow-[0_2px_12px_-6px_rgba(35,31,29,0.06)] md:p-6">
          {/* ==================== TAB 1: TÀI KHOẢN ==================== */}
          {activeSection === "account" && (
            <div className="space-y-6">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold text-ink">Tài khoản &amp; Hồ sơ</h2>
                  <p className="mt-0.5 text-xs text-muted">
                    Quản lý thông tin cá nhân và bảo mật mật khẩu đăng nhập.
                  </p>
                </div>
                {authenticated ? (
                  <Badge tone="neutral">Lưu trên tài khoản · cần bấm Lưu</Badge>
                ) : null}
              </div>

              {!authenticated ? (
                <div className="rounded-xl border border-line bg-bg-secondary p-5">
                  <div className="text-sm font-semibold text-ink">Bạn đang ở chế độ Khách</div>
                  <p className="mt-1 text-xs leading-relaxed text-muted">
                    Đăng nhập hoặc tạo tài khoản mới để lưu thông tin cá nhân, đồng bộ không gian làm việc và tài liệu của bạn an toàn.
                  </p>
                  <div className="mt-4 flex flex-wrap gap-2.5">
                    <Button size="sm" onClick={() => navigate("/login")}>
                      Đăng nhập
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => navigate("/login?mode=register")}
                    >
                      Đăng ký tài khoản mới
                    </Button>
                  </div>
                </div>
              ) : (
                <>
                  <form
                    className="space-y-4 border-t border-line pt-4"
                    onSubmit={async (e) => {
                      e.preventDefault()
                      if (!lastName.trim() && !firstName.trim()) {
                        toast({ title: "Vui lòng nhập họ và tên", tone: "error" })
                        return
                      }
                      setSavingProfile(true)
                      try {
                        const updated = await updateProfile({
                          first_name: firstName.trim(),
                          last_name: lastName.trim(),
                          phone: phone.trim(),
                          organization: organization.trim(),
                          role_title: roleTitle.trim(),
                        })
                        toast({
                          title: "Đã lưu hồ sơ cá nhân",
                          description: `Tên hiển thị: ${updated.name}`,
                          tone: "success",
                        })
                      } catch (err) {
                        toast({
                          title: "Không thể cập nhật hồ sơ",
                          description: err instanceof Error ? err.message : "Lỗi kết nối",
                          tone: "error",
                        })
                      } finally {
                        setSavingProfile(false)
                      }
                    }}
                  >
                    <div className="flex items-center gap-3.5 rounded-xl border border-line bg-bg-secondary p-3.5">
                      <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-brand text-sm font-bold text-white">
                        {(user?.name || user?.email || "U").slice(0, 2).toUpperCase()}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm font-semibold text-ink">{user?.name}</div>
                        <div className="truncate text-xs text-muted">{user?.email}</div>
                      </div>
                      <Badge tone="success">Đã xác thực</Badge>
                    </div>

                    <div className="grid gap-4 sm:grid-cols-2">
                      <FormField label="Họ và tên đệm">
                        <Input
                          value={lastName}
                          onChange={(e) => setLastName(e.target.value)}
                          placeholder="Nguyễn Văn"
                        />
                      </FormField>
                      <FormField label="Tên gọi">
                        <Input
                          value={firstName}
                          onChange={(e) => setFirstName(e.target.value)}
                          placeholder="Minh"
                        />
                      </FormField>
                    </div>

                    <div className="grid gap-4 sm:grid-cols-2">
                      <FormField label="Số điện thoại">
                        <Input
                          value={phone}
                          onChange={(e) => setPhone(e.target.value)}
                          placeholder="0905 123 456"
                        />
                      </FormField>
                      <FormField label="Vai trò">
                        <Select value={roleTitle} onChange={(e) => setRoleTitle(e.target.value)}>
                          <option value="Sinh viên">Sinh viên</option>
                          <option value="Giảng viên / Giáo viên">Giảng viên / Giáo viên</option>
                          <option value="Nghiên cứu viên">Nghiên cứu viên</option>
                          <option value="Kỹ sư AI / Phần mềm">Kỹ sư AI / Phần mềm</option>
                          <option value="Chuyên viên phân tích">Chuyên viên phân tích</option>
                          <option value="Khác">Khác</option>
                        </Select>
                      </FormField>
                    </div>

                    <FormField label="Trường học / Cơ quan / Tổ chức">
                      <Input
                        value={organization}
                        onChange={(e) => setOrganization(e.target.value)}
                        placeholder="VD: Trường ĐH Bách Khoa - ĐH Đà Nẵng"
                      />
                    </FormField>

                    <p className="flex items-start gap-1.5 text-xs text-muted">
                      <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" />
                      <span>
                        Tác động: Tên hiển thị mới sẽ cập nhật trên thanh tiêu đề và lời chào ở trang Hub.
                      </span>
                    </p>

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={async () => {
                          const revoked = await logout()
                          navigate("/")
                          if (!revoked) {
                            toast({
                              title: "Chưa thu hồi được phiên trên máy chủ",
                              tone: "warning",
                            })
                          }
                        }}
                      >
                        Đăng xuất tài khoản
                      </Button>
                      <div className="flex flex-wrap items-center gap-2">
                        {profileDirty ? (
                          <>
                            <span className="text-xs font-medium text-warning">Chưa lưu</span>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              disabled={savingProfile}
                              leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
                              onClick={resetProfileDraft}
                            >
                              Hủy thay đổi
                            </Button>
                          </>
                        ) : null}
                        <Button
                          type="submit"
                          size="sm"
                          disabled={!profileDirty || savingProfile}
                          loading={savingProfile}
                        >
                          Lưu thay đổi
                        </Button>
                      </div>
                    </div>
                  </form>

                  <form
                    className="space-y-4 border-t border-line pt-5"
                    onSubmit={async (e) => {
                      e.preventDefault()
                      if (newPassword.length < 8) {
                        toast({ title: "Mật khẩu mới cần tối thiểu 8 ký tự", tone: "error" })
                        return
                      }
                      if (newPassword !== confirmNewPassword) {
                        toast({ title: "Mật khẩu xác nhận không khớp", tone: "error" })
                        return
                      }
                      setSavingPassword(true)
                      try {
                        await changePassword(currentPassword, newPassword)
                        setCurrentPassword("")
                        setNewPassword("")
                        setConfirmNewPassword("")
                        toast({
                          title: "Đã đổi mật khẩu. Vui lòng đăng nhập lại.",
                          tone: "success",
                        })
                        clearSession()
                        navigate("/login")
                      } catch (err) {
                        toast({
                          title: "Không thể đổi mật khẩu",
                          description: err instanceof Error ? err.message : "Lỗi kết nối",
                          tone: "error",
                        })
                      } finally {
                        setSavingPassword(false)
                      }
                    }}
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <KeyRound className="h-4 w-4 text-muted" />
                        <h3 className="text-sm font-semibold text-ink">Đổi mật khẩu</h3>
                      </div>
                      <p className="mt-1 flex items-start gap-1.5 text-xs text-muted">
                        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" />
                        <span>
                          Tác động: Sau khi cập nhật mật khẩu thành công, phiên hiện tại sẽ tự đăng xuất để bạn đăng nhập lại bằng mật khẩu mới.
                        </span>
                      </p>
                    </div>

                    <div className="grid gap-3.5 sm:grid-cols-3">
                      <FormField label="Mật khẩu hiện tại">
                        <div className="relative">
                          <Input
                            type={showCurrentPwd ? "text" : "password"}
                            required
                            value={currentPassword}
                            onChange={(e) => setCurrentPassword(e.target.value)}
                            placeholder="••••••••"
                            className="pr-9"
                          />
                          <button
                            type="button"
                            onClick={() => setShowCurrentPwd((v) => !v)}
                            aria-label={
                              showCurrentPwd ? "Ẩn mật khẩu hiện tại" : "Hiện mật khẩu hiện tại"
                            }
                            aria-pressed={showCurrentPwd}
                            className="absolute top-1/2 right-2.5 -translate-y-1/2 cursor-pointer rounded p-1 text-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                          >
                            {showCurrentPwd ? (
                              <EyeOff className="h-3.5 w-3.5" />
                            ) : (
                              <Eye className="h-3.5 w-3.5" />
                            )}
                          </button>
                        </div>
                      </FormField>

                      <FormField label="Mật khẩu mới (≥ 8 ký tự)">
                        <div className="relative">
                          <Input
                            type={showNewPwd ? "text" : "password"}
                            required
                            minLength={8}
                            value={newPassword}
                            onChange={(e) => setNewPassword(e.target.value)}
                            placeholder="••••••••"
                            className="pr-9"
                          />
                          <button
                            type="button"
                            onClick={() => setShowNewPwd((v) => !v)}
                            aria-label={showNewPwd ? "Ẩn mật khẩu mới" : "Hiện mật khẩu mới"}
                            aria-pressed={showNewPwd}
                            className="absolute top-1/2 right-2.5 -translate-y-1/2 cursor-pointer rounded p-1 text-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                          >
                            {showNewPwd ? (
                              <EyeOff className="h-3.5 w-3.5" />
                            ) : (
                              <Eye className="h-3.5 w-3.5" />
                            )}
                          </button>
                        </div>
                      </FormField>

                      <FormField label="Xác nhận mật khẩu mới">
                        <div className="relative">
                          <Input
                            type={showConfirmPwd ? "text" : "password"}
                            required
                            minLength={8}
                            value={confirmNewPassword}
                            onChange={(e) => setConfirmNewPassword(e.target.value)}
                            placeholder="••••••••"
                            className="pr-9"
                          />
                          <button
                            type="button"
                            onClick={() => setShowConfirmPwd((v) => !v)}
                            aria-label={
                              showConfirmPwd ? "Ẩn xác nhận mật khẩu" : "Hiện xác nhận mật khẩu"
                            }
                            aria-pressed={showConfirmPwd}
                            className="absolute top-1/2 right-2.5 -translate-y-1/2 cursor-pointer rounded p-1 text-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                          >
                            {showConfirmPwd ? (
                              <EyeOff className="h-3.5 w-3.5" />
                            ) : (
                              <Eye className="h-3.5 w-3.5" />
                            )}
                          </button>
                        </div>
                      </FormField>
                    </div>

                    <div className="flex flex-wrap items-center justify-end gap-2">
                      {hasPasswordDraft ? (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={savingPassword}
                          onClick={() => {
                            setCurrentPassword("")
                            setNewPassword("")
                            setConfirmNewPassword("")
                          }}
                        >
                          Xóa nội dung
                        </Button>
                      ) : null}
                      <Button type="submit" variant="outline" size="sm" loading={savingPassword}>
                        Cập nhật mật khẩu
                      </Button>
                    </div>
                  </form>
                </>
              )}
            </div>
          )}

          {/* ==================== TAB 2: MÔ HÌNH AI & HIỆU NĂNG ==================== */}
          {activeSection === "ai" && (
            <div className="space-y-6">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold text-ink">Mô hình AI</h2>
                  <p className="mt-0.5 text-xs text-muted">
                    Chọn mô hình chạy cục bộ trên máy hoặc kết nối API Cloud tùy chọn.
                  </p>
                </div>
                <Badge tone={isOllamaReady ? "success" : currentStatus.backendOnline ? "warning" : "neutral"}>
                  {isOllamaReady
                    ? "Ollama đang chạy"
                    : currentStatus.backendOnline
                      ? "Ollama chưa chạy"
                      : "Ngoại tuyến"}
                </Badge>
              </div>

              {/* Mô hình Local (Ollama) */}
              <div className="space-y-2.5 border-t border-line pt-4">
                <div className="flex items-center justify-between gap-2">
                  <label className="text-xs font-semibold text-ink">
                    Mô hình Local (Ollama)
                  </label>
                  {selectedModelValue !== "auto" ? (
                    <button
                      type="button"
                      onClick={() => {
                        updateSettings({ localLlmModel: "auto" })
                        toast({ title: "Đã quay lại Tự động (Khuyên dùng)", tone: "success" })
                      }}
                      className="cursor-pointer text-xs font-medium text-brand hover:underline"
                    >
                      Về Tự động
                    </button>
                  ) : null}
                </div>

                <SelectDropdown
                  ariaLabel="Mô hình Local (Ollama)"
                  value={selectedModelValue}
                  options={localModelOptions}
                  onChange={(nextValue) => {
                    updateSettings({ localLlmModel: nextValue })
                    toast({
                      title: "Đã chọn mô hình mặc định",
                      description: nextValue === "auto" ? "Tự động (Khuyên dùng)" : nextValue,
                      tone: "success",
                    })
                  }}
                />

                <p className="text-xs text-muted">
                  {selectedModelValue === "auto"
                    ? installedModels.length > 0
                      ? `Tự chọn mô hình phù hợp nhất trong số ${installedModels.length} mô hình đã cài trên máy.`
                      : "Chưa phát hiện mô hình Ollama — hệ thống sẽ tự chọn khi kết nối lại."
                    : `Đang ưu tiên dùng ${selectedModelValue} cho mọi cuộc trò chuyện. Chọn lại Tự động bất cứ lúc nào.`}
                </p>
              </div>

              {/* Hybrid Cloud API (BYOK) — Progressive Disclosure */}
              <div className="space-y-3 border-t border-line pt-5">
                <div className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-line bg-bg-secondary/40 p-4">
                  <div className="flex min-w-0 flex-1 items-start gap-2.5">
                    <Cloud className="mt-0.5 h-4 w-4 shrink-0 text-brand" />
                    <div className="min-w-0">
                      <h3 className="text-sm font-semibold text-ink">
                        Hybrid Cloud API (Tùy chọn nâng cao)
                      </h3>
                      <p className="mt-0.5 text-xs text-muted">
                        {cloudEnabled
                          ? "Đang bật — câu hỏi ưu tiên gửi tới API Cloud để trả lời nhanh hơn và tự chuyển về Ollama nếu mất mạng."
                          : "Mặc định tắt — mọi câu hỏi chạy 100% cục bộ. Chỉ mở nếu bạn muốn dùng API Key cá nhân để phản hồi nhanh hơn."}
                      </p>
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <Badge tone={cloudEnabled && cloudHasApiKey ? "success" : "neutral"}>
                      {cloudEnabled && cloudHasApiKey
                        ? `Cloud · ${cloudProvider === "gemini" ? "Gemini" : "OpenAI"}`
                        : "Ưu tiên cục bộ"}
                    </Badge>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      aria-expanded={isCloudExpanded}
                      onClick={() => setCloudExpandedOverride(!isCloudExpanded)}
                    >
                      <span>{isCloudExpanded ? "Thu gọn" : "Thiết lập"}</span>
                      {isCloudExpanded ? (
                        <ChevronUp className="h-3.5 w-3.5" />
                      ) : (
                        <ChevronDown className="h-3.5 w-3.5" />
                      )}
                    </Button>
                  </div>
                </div>

                {isCloudExpanded ? (
                  !authenticated ? (
                    <div className="rounded-xl border border-line bg-bg-secondary/60 p-3.5 text-xs text-muted">
                      Đăng nhập tài khoản để lưu và quản lý API Key cá nhân trên máy chủ cục bộ.
                    </div>
                  ) : (
                    <form
                      onSubmit={(e) => void handleSaveCloudConfig(e)}
                      className="space-y-4 rounded-xl border border-line bg-bg-secondary/40 p-4"
                    >
                      <p className="flex items-start gap-1.5 rounded-lg border border-line bg-bg px-3 py-2 text-xs text-muted">
                        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand" />
                        <span>
                          Tác động &amp; quay lại: Nội dung câu hỏi sẽ gửi tới nhà cung cấp đã chọn khi bật. Bỏ chọn công tắc hoặc bấm Xóa API Key bất cứ lúc nào để quay về 100% cục bộ.
                        </span>
                      </p>

                      <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-line bg-bg p-3 transition-colors hover:bg-bg-hover">
                        <input
                          type="checkbox"
                          checked={cloudEnabled}
                          disabled={savingCloudConfig}
                          onChange={(e) => setCloudEnabled(e.target.checked)}
                          className="mt-0.5 h-4 w-4 accent-brand"
                        />
                        <div>
                          <div className="text-xs font-semibold text-ink">
                            Bật chế độ Hybrid Cloud API
                          </div>
                          <div className="mt-0.5 text-xs text-muted">
                            Khi bật và có khóa hợp lệ, câu hỏi ưu tiên gọi Cloud API; nếu lỗi mạng sẽ tự chuyển về Ollama trên máy.
                          </div>
                        </div>
                      </label>

                      <div className="grid gap-3.5 sm:grid-cols-2">
                        <FormField label="Nhà cung cấp">
                          <Select
                            value={cloudProvider}
                            disabled={savingCloudConfig}
                            onChange={(e) =>
                              handleCloudProviderChange(e.target.value as CloudByokProvider)
                            }
                          >
                            <option value="gemini">Google Gemini (AI Studio)</option>
                            <option value="openai">
                              OpenAI-compatible (OpenAI / Groq / OpenRouter)
                            </option>
                          </Select>
                        </FormField>

                        <FormField label="Tên model Cloud">
                          <Input
                            value={cloudModel}
                            disabled={savingCloudConfig}
                            onChange={(e) => setCloudModel(e.target.value)}
                            placeholder={
                              cloudProvider === "gemini" ? "gemini-2.5-flash" : "gpt-4o-mini"
                            }
                          />
                        </FormField>
                      </div>

                      {cloudProvider === "openai" && (
                        <FormField label="Base URL (Tùy chọn cho OpenAI-compatible)">
                          <Input
                            value={cloudBaseUrl}
                            disabled={savingCloudConfig}
                            onChange={(e) => setCloudBaseUrl(e.target.value)}
                            placeholder="https://api.openai.com/v1"
                          />
                        </FormField>
                      )}

                      <FormField
                        label={
                          endpointChanged
                            ? "API Key mới (bắt buộc khi đổi nhà cung cấp / URL)"
                            : cloudHasApiKey
                              ? `API Key (Đã lưu: ${cloudMaskedKey} — để trống để giữ nguyên)`
                              : "API Key"
                        }
                      >
                        <div className="relative flex items-center gap-2">
                          <Input
                            type={showCloudApiKey ? "text" : "password"}
                            value={cloudApiKeyInput}
                            disabled={savingCloudConfig}
                            onChange={(e) => setCloudApiKeyInput(e.target.value)}
                            placeholder={
                              endpointChanged
                                ? "Nhập API Key cho cấu hình mới..."
                                : cloudHasApiKey
                                  ? "Nhập API Key mới để thay thế..."
                                  : cloudProvider === "gemini"
                                    ? "AIza..."
                                    : "sk-..."
                            }
                            autoComplete="off"
                          />
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => setShowCloudApiKey((v) => !v)}
                            aria-label={showCloudApiKey ? "Ẩn API Key" : "Hiện API Key"}
                            aria-pressed={showCloudApiKey}
                          >
                            {showCloudApiKey ? (
                              <EyeOff className="h-3.5 w-3.5" />
                            ) : (
                              <Eye className="h-3.5 w-3.5" />
                            )}
                          </Button>
                        </div>
                        {endpointChanged && !cloudApiKeyInput.trim() && (
                          <p className="mt-1 text-xs text-warning">
                            Khóa cũ sẽ được xóa khi đổi nhà cung cấp hoặc Base URL để đảm bảo an toàn.
                          </p>
                        )}
                      </FormField>

                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                        <span className="text-xs text-muted">
                          Khóa chỉ lưu cục bộ trên máy của bạn và không chia sẻ ra bên ngoài.
                        </span>
                        <div className="flex items-center gap-2">
                          {cloudHasApiKey && (
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              disabled={savingCloudConfig}
                              onClick={() => void handleClearCloudKey()}
                            >
                              Xóa API Key
                            </Button>
                          )}
                          <Button type="submit" size="sm" loading={savingCloudConfig}>
                            Lưu cấu hình Cloud
                          </Button>
                        </div>
                      </div>
                    </form>
                  )
                ) : null}
              </div>
            </div>
          )}

          {/* ==================== TAB 3: QUYỀN RIÊNG TƯ & DỮ LIỆU ==================== */}
          {activeSection === "privacy" && (
            <div className="space-y-6">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold text-ink">Quyền riêng tư &amp; Dữ liệu</h2>
                  <p className="mt-0.5 text-xs text-muted">
                    Kiểm soát tìm kiếm bên ngoài và quản lý dữ liệu không gian làm việc trên thiết bị.
                  </p>
                </div>
                <Badge tone="neutral">Tự động lưu trên máy này</Badge>
              </div>

              {/* Tóm tắt mức riêng tư hiện tại + khôi phục mặc định an toàn */}
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-bg-secondary/50 px-4 py-3 text-xs">
                <div className="flex flex-wrap items-center gap-2.5">
                  <Badge tone={webSearchEnabled ? "warning" : "success"}>
                    {webSearchEnabled ? "Có tra cứu Web" : "100% nội bộ trên máy"}
                  </Badge>
                  <span className="text-muted">
                    {webSearchEnabled
                      ? "AI có thể tìm thêm thông tin trên Internet khi tài liệu nội bộ chưa đủ."
                      : "Mọi câu hỏi chỉ tra cứu trong tài liệu của bạn."}
                  </span>
                </div>
                {!isPrivacyDefault ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
                    onClick={handleResetPrivacyDefaults}
                  >
                    Về mặc định an toàn
                  </Button>
                ) : null}
              </div>

              <div className="space-y-3 border-t border-line pt-4">
                <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-line bg-bg p-3.5 transition-colors hover:bg-bg-hover">
                  <input
                    type="checkbox"
                    checked={webSearchEnabled}
                    onChange={(e) => updateSettings({ webSearchEnabled: e.target.checked })}
                    className="mt-0.5 h-4 w-4 accent-brand"
                  />
                  <div>
                    <div className="text-xs font-semibold text-ink">
                      Cho phép tìm kiếm Web (Web / Hybrid)
                    </div>
                    <div className="mt-0.5 text-xs text-muted">
                      Khi bật: AI có thể tìm thêm thông tin mới trên Web khi hỏi đáp. Khi tắt: Không gửi truy vấn ra Internet.
                    </div>
                  </div>
                </label>

                <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-line bg-bg p-3.5 transition-colors hover:bg-bg-hover">
                  <input
                    type="checkbox"
                    checked={confirmBeforeExternal}
                    onChange={(e) => updateSettings({ confirmBeforeExternal: e.target.checked })}
                    className="mt-0.5 h-4 w-4 accent-brand"
                  />
                  <div>
                    <div className="text-xs font-semibold text-ink">
                      Cảnh báo khi truy vấn gửi ra bên ngoài
                    </div>
                    <div className="mt-0.5 text-xs text-muted">
                      Khi bật: Hiện nhắc nhở trong khung chat trước khi gửi câu hỏi tìm Web. Khi tắt: Không hiện bước nhắc trung gian.
                    </div>
                    {!webSearchEnabled ? (
                      <div className="mt-1 text-xs text-muted/80">
                        Chỉ áp dụng khi đã bật tìm kiếm Web ở trên.
                      </div>
                    ) : null}
                  </div>
                </label>
              </div>

              <div className="space-y-3 border-t border-line pt-5">
                <h3 className="text-sm font-semibold text-ink">Tóm tắt dữ liệu hiện tại</h3>
                <div className="grid grid-cols-3 gap-3">
                  <div className="rounded-xl border border-line bg-bg-secondary/50 p-3.5">
                    <div className="text-xs text-muted">Tài liệu sẵn sàng</div>
                    <div className="mt-1 text-lg font-bold text-ink tabular-nums">{readyDocs}</div>
                    {failedDocs > 0 ? (
                      <div className="mt-0.5 text-xs text-error">{failedDocs} lỗi xử lý</div>
                    ) : null}
                  </div>
                  <div className="rounded-xl border border-line bg-bg-secondary/50 p-3.5">
                    <div className="text-xs text-muted">Ghi chú</div>
                    <div className="mt-1 text-lg font-bold text-ink tabular-nums">
                      {notes.length}
                    </div>
                  </div>
                  <div className="rounded-xl border border-line bg-bg-secondary/50 p-3.5">
                    <div className="text-xs text-muted">Hội thoại</div>
                    <div className="mt-1 text-lg font-bold text-ink tabular-nums">
                      {conversations.length}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* ==================== TAB 4: GIAO DIỆN & HỆ THỐNG ==================== */}
          {activeSection === "system" && (
            <div className="space-y-6">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold text-ink">Giao diện &amp; Hệ thống</h2>
                  <p className="mt-0.5 text-xs text-muted">
                    Chọn chế độ hiển thị Sáng / Tối và kiểm tra trạng thái kết nối thực tế.
                  </p>
                </div>
                <Badge tone="neutral">Áp dụng ngay lập tức</Badge>
              </div>

              {/* Chọn giao diện Sáng / Tối với swatch đúng màu Pebble */}
              <div className="space-y-3 border-t border-line pt-4">
                <h3 className="text-sm font-semibold text-ink">Giao diện hiển thị</h3>
                <div className="grid gap-3 sm:grid-cols-2">
                  <button
                    type="button"
                    onClick={() => setTheme("light")}
                    className={cn(
                      "flex cursor-pointer items-center gap-3.5 rounded-xl border p-3.5 text-left transition-colors",
                      theme === "light"
                        ? "border-brand bg-brand-soft/45"
                        : "border-line bg-bg hover:bg-bg-hover",
                    )}
                  >
                    <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[#EAE2D9] bg-[#FAF8F5] text-[#C8754B]">
                      <Sun className="h-4.5 w-4.5" />
                    </span>
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-ink">Chế độ Sáng</div>
                      <div className="text-xs text-muted">Nền kem ấm dịu mắt, phù hợp không gian đủ sáng.</div>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setTheme("dark")}
                    className={cn(
                      "flex cursor-pointer items-center gap-3.5 rounded-xl border p-3.5 text-left transition-colors",
                      theme === "dark"
                        ? "border-brand bg-brand-soft/45"
                        : "border-line bg-bg hover:bg-bg-hover",
                    )}
                  >
                    <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[#332D29] bg-[#161412] text-[#E08D63]">
                      <Moon className="h-4.5 w-4.5" />
                    </span>
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-ink">Chế độ Tối</div>
                      <div className="text-xs text-muted">Nền tối ấm giảm chói, dễ chịu khi dùng buổi tối.</div>
                    </div>
                  </button>
                </div>
                <p className="flex items-start gap-1.5 text-xs text-muted">
                  <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" />
                  <span>
                    Áp dụng ngay lập tức — bạn có thể đổi lại bất cứ lúc nào tại đây hoặc từ menu hồ sơ góc trên phải.
                  </span>
                </p>
              </div>

              {/* Trạng thái kết nối thực tế */}
              <div className="space-y-3 border-t border-line pt-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-ink">Trạng thái kết nối</h3>
                  <Button
                    size="sm"
                    variant="outline"
                    loading={checking}
                    leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
                    onClick={() => void checkBackend()}
                  >
                    Kiểm tra kết nối
                  </Button>
                </div>

                <div className="divide-y divide-line overflow-hidden rounded-xl border border-line">
                  <div className="flex items-center justify-between gap-3 px-4 py-3 text-xs">
                    <div>
                      <div className="font-semibold text-ink">Máy chủ Backend</div>
                      <div className="text-muted">
                        {currentStatus.backendOnline
                          ? "Dịch vụ xử lý tài liệu và đồng bộ dữ liệu đang hoạt động."
                          : "Chưa kết nối — hãy khởi chạy backend rồi bấm Kiểm tra kết nối."}
                      </div>
                    </div>
                    <Badge tone={currentStatus.backendOnline ? "success" : "neutral"}>
                      {currentStatus.backendOnline ? "Đã kết nối" : "Ngoại tuyến"}
                    </Badge>
                  </div>

                  <div className="flex items-center justify-between gap-3 px-4 py-3 text-xs">
                    <div>
                      <div className="font-semibold text-ink">Local AI Runtime (Ollama)</div>
                      <div className="text-muted">
                        {isOllamaReady
                          ? `${installedModels.length} mô hình sẵn sàng trên máy`
                          : currentStatus.backendOnline
                            ? "Ollama chưa mở — hãy mở ứng dụng Ollama trên máy rồi bấm Kiểm tra kết nối."
                            : "Chưa thể kiểm tra khi backend ngoại tuyến — hãy khởi chạy backend trước."}
                      </div>
                    </div>
                    <Badge
                      tone={
                        isOllamaReady
                          ? "success"
                          : currentStatus.backendOnline
                            ? "warning"
                            : "neutral"
                      }
                    >
                      {isOllamaReady
                        ? "Đang chạy"
                        : currentStatus.backendOnline
                          ? "Chưa khởi động"
                          : "Ngoại tuyến"}
                    </Badge>
                  </div>

                  {currentStatus.hardwareProfile?.memoryStatus ? (
                    <div className="flex items-center justify-between gap-3 px-4 py-3 text-xs">
                      <div>
                        <div className="font-semibold text-ink">Bộ nhớ RAM / VRAM AI</div>
                        <div className="text-muted">
                          Còn trống {currentStatus.hardwareProfile.memoryStatus.availableRamGb} /{" "}
                          {currentStatus.hardwareProfile.memoryStatus.totalRamGb} GB
                        </div>
                      </div>
                      <Badge
                        tone={
                          currentStatus.hardwareProfile.memoryStatus.pressure === "low"
                            ? "warning"
                            : "success"
                        }
                      >
                        {currentStatus.hardwareProfile.memoryStatus.pressure === "low"
                          ? "RAM thấp"
                          : currentStatus.hardwareProfile.memoryStatus.pressure === "abundant"
                            ? "RAM dồi dào"
                            : "Ổn định"}
                      </Badge>
                    </div>
                  ) : null}

                  <div className="flex items-center justify-between gap-3 px-4 py-3 text-xs">
                    <div>
                      <div className="font-semibold text-ink">Chế độ dữ liệu</div>
                      <div className="text-muted">{currentStatus.message}</div>
                    </div>
                    <Badge tone={currentStatus.usingMock ? "warning" : "success"}>
                      {currentStatus.usingMock ? "Chế độ dùng thử" : "Đồng bộ máy chủ"}
                    </Badge>
                  </div>
                </div>
              </div>

              {currentStatus.backendOnline && currentStatus.observability ? (
                <div className="space-y-4 rounded-xl border border-line bg-bg-secondary/20 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-ink">
                        Hiệu năng &amp; Observability (Realtime)
                      </h3>
                      <p className="text-[11px] text-muted">
                        Đo lường độ trễ từng tầng RAG (Avg / P50 / P95), tỷ lệ Query Cache Hit và hàng đợi AI.
                      </p>
                    </div>
                    <Badge tone="neutral">
                      {currentStatus.observability.totalTurns} lượt truy vấn
                    </Badge>
                  </div>

                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-lg border border-line bg-white p-3">
                      <div className="text-[11px] text-muted">Query Cache Hit</div>
                      <div className="mt-0.5 text-base font-semibold text-ink">
                        {currentStatus.observability.queryCache.hitRatePct}%
                      </div>
                      <div className="text-[10px] text-muted">
                        {currentStatus.observability.queryCache.hits} hit ·{" "}
                        {currentStatus.observability.queryCache.entries}/
                        {currentStatus.observability.queryCache.maxEntries} mục
                      </div>
                    </div>

                    <div className="rounded-lg border border-line bg-white p-3">
                      <div className="text-[11px] text-muted">Hàng đợi Ollama</div>
                      <div className="mt-0.5 text-base font-semibold text-ink">
                        {currentStatus.aiQueue?.active ?? 0}/
                        {currentStatus.aiQueue?.maxConcurrency ?? 1}
                      </div>
                      <div className="text-[10px] text-muted">
                        Đang chờ: {currentStatus.aiQueue?.waiting ?? 0} yêu cầu
                      </div>
                    </div>

                    <div className="rounded-lg border border-line bg-white p-3">
                      <div className="text-[11px] text-muted">Embedding BGE-M3</div>
                      <div className="mt-0.5 text-base font-semibold text-ink">
                        {currentStatus.denseRetrieval?.loaded
                          ? "Warm"
                          : currentStatus.denseRetrieval?.loading
                            ? "Đang nạp"
                            : "Cold"}
                      </div>
                      <div className="text-[10px] text-muted">
                        {currentStatus.denseRetrieval?.activeBackend ?? "cpu"}
                        {currentStatus.denseRetrieval?.lastLoadSeconds != null
                          ? ` · ${currentStatus.denseRetrieval.lastLoadSeconds}s`
                          : ""}
                      </div>
                    </div>

                    <div className="rounded-lg border border-line bg-white p-3">
                      <div className="text-[11px] text-muted">Tổng độ trễ (P50)</div>
                      <div className="mt-0.5 text-base font-semibold text-ink">
                        {Math.round(currentStatus.observability.latency.totalMs.p50Ms)} ms
                      </div>
                      <div className="text-[10px] text-muted">
                        P95: {Math.round(currentStatus.observability.latency.totalMs.p95Ms)} ms
                      </div>
                    </div>
                  </div>

                  <div className="overflow-x-auto rounded-lg border border-line bg-white">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-line bg-bg-secondary/40 text-[11px] text-muted">
                        <tr>
                          <th className="px-3 py-2 font-medium">Tầng xử lý</th>
                          <th className="px-3 py-2 font-medium text-right">Trung bình</th>
                          <th className="px-3 py-2 font-medium text-right">P50</th>
                          <th className="px-3 py-2 font-medium text-right">P95</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line">
                        {(
                          [
                            ["Hybrid Retrieval (FTS5 + Dense)", currentStatus.observability.latency.retrievalMs],
                            ["Cross-Encoder Reranker", currentStatus.observability.latency.rerankMs],
                            ["Python Sandbox Verification", currentStatus.observability.latency.sandboxMs],
                            ["LLM Generation", currentStatus.observability.latency.llmMs],
                            ["Tổng thời gian lượt (Total)", currentStatus.observability.latency.totalMs],
                          ] as const
                        ).map(([label, stat]) => (
                          <tr key={label}>
                            <td className="px-3 py-2 font-medium text-ink">{label}</td>
                            <td className="px-3 py-2 text-right tabular-nums text-muted">
                              {stat.avgMs.toFixed(1)} ms
                            </td>
                            <td className="px-3 py-2 text-right tabular-nums text-ink">
                              {stat.p50Ms.toFixed(1)} ms
                            </td>
                            <td className="px-3 py-2 text-right tabular-nums text-ink">
                              {stat.p95Ms.toFixed(1)} ms
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : null}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
