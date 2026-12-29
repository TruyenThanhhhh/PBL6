import { useEffect, useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import {
  Activity,
  Bot,
  Cloud,
  Cpu,
  Database,
  Eye,
  EyeOff,
  KeyRound,
  Palette,
  RefreshCw,
  Settings,
  Shield,
  Sun,
  Moon,
  Trash2,
  User,
  Zap,
} from "lucide-react"
import { ConfirmDialog } from "@/components/common/NameDialog"
import { PageHeader } from "@/components/common/PageHeader"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { FormField, Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { useAuthSession } from "@/hooks/useAuthSession"
import { useAppStore } from "@/store/app-store"
import {
  fetchCloudConfigApi,
  fetchSystemStatus,
  freeSystemMemoryApi,
  updateCloudConfigApi,
  updateHardwareProfileApi,
  type CloudByokProvider,
} from "@/services/api"
import { changePassword, clearSession, logout, updateProfile } from "@/services/auth-service"
import type { AIMode, HardwareProfileMode } from "@/types"

type SettingsSection =
  | "account"
  | "general"
  | "appearance"
  | "models"
  | "storage"
  | "privacy"
  | "status"

const SECTIONS: { id: SettingsSection; label: string; icon: typeof Settings }[] = [
  { id: "account", label: "Hồ sơ cá nhân", icon: User },
  { id: "general", label: "General", icon: Settings },
  { id: "appearance", label: "Appearance", icon: Palette },
  { id: "models", label: "AI Models", icon: Bot },
  { id: "storage", label: "Storage & Indexing", icon: Database },
  { id: "privacy", label: "Privacy", icon: Shield },
  { id: "status", label: "System Status", icon: Activity },
]

export function SettingsPage() {
  const navigate = useNavigate()
  const { user, authenticated } = useAuthSession()
  const [searchParams, setSearchParams] = useSearchParams()
  const paramSection = searchParams.get("section") as SettingsSection | null
  const activeSection: SettingsSection =
    SECTIONS.find((s) => s.id === paramSection)?.id ?? "account"

  const setSection = (id: SettingsSection) => {
    setSearchParams({ section: id })
  }

  const [firstName, setFirstName] = useState(user?.first_name ?? "")
  const [lastName, setLastName] = useState(user?.last_name ?? "")
  const [phone, setPhone] = useState(user?.phone ?? "")
  const [organization, setOrganization] = useState(user?.organization ?? "")
  const [roleTitle, setRoleTitle] = useState(user?.role_title || "Sinh viên")
  const [savingProfile, setSavingProfile] = useState(false)

  const [currentPassword, setCurrentPassword] = useState("")
  const [newPassword, setNewPassword] = useState("")
  const [confirmNewPassword, setConfirmNewPassword] = useState("")
  const [savingPassword, setSavingPassword] = useState(false)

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
  const language = useAppStore((s) => s.language)
  const defaultAiMode = useAppStore((s) => s.defaultAiMode)
  const webSearchEnabled = useAppStore((s) => s.webSearchEnabled)
  const confirmBeforeExternal = useAppStore((s) => s.confirmBeforeExternal)
  const localLlmModel = useAppStore((s) => s.localLlmModel)
  const embeddingModel = useAppStore((s) => s.embeddingModel)
  const vectorDb = useAppStore((s) => s.vectorDb)
  const storagePath = useAppStore((s) => s.storagePath)
  const updateSettings = useAppStore((s) => s.updateSettings)
  const setAiMode = useAppStore((s) => s.setAiMode)
  const setStatus = useAppStore((s) => s.setStatus)
  const currentStatus = useAppStore((s) => s.status)
  const workspaces = useAppStore((s) => s.workspaces)
  const currentWorkspaceId = useAppStore((s) => s.currentWorkspaceId)
  const setCurrentWorkspace = useAppStore((s) => s.setCurrentWorkspace)
  const documents = useAppStore((s) => s.documents)
  const conversations = useAppStore((s) => s.conversations)
  const notes = useAppStore((s) => s.notes)
  const clearLocalData = useAppStore((s) => s.clearLocalData)
  const toast = useAppStore((s) => s.toast)

  const [checking, setChecking] = useState(false)
  const [savingHwProfile, setSavingHwProfile] = useState(false)
  const [freeingRam, setFreeingRam] = useState(false)
  const [confirmResetOpen, setConfirmResetOpen] = useState(false)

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
  const [loadingCloudConfig, setLoadingCloudConfig] = useState(false)
  const [savingCloudConfig, setSavingCloudConfig] = useState(false)

  useEffect(() => {
    if (activeSection !== "models" || !authenticated) return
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
      } finally {
        if (!cancelled) setLoadingCloudConfig(false)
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
          "Bạn đã thay đổi Provider hoặc Base URL. Để tránh rò rỉ khóa cũ, vui lòng nhập API Key mới cho endpoint này.",
        tone: "error",
      })
      return
    }
    if (cloudEnabled && !trimmedKey && !cloudHasApiKey) {
      toast({
        title: "Chưa có API Key",
        description: "Vui lòng nhập API Key trước khi bật chế độ Hybrid BYOK Cloud.",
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
          : "Đã lưu cấu hình Cloud (đang ở chế độ Local-First)",
        description: updated.enabled
          ? `Model đang dùng: ${updated.model}`
          : "Hệ thống tiếp tục ưu tiên thực thi cục bộ qua Ollama.",
        tone: "success",
      })
    } catch (err) {
      toast({
        title: "Không thể lưu cấu hình Cloud API",
        description: err instanceof Error ? err.message : "Kiểm tra kết nối Backend",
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
        description: "Hệ thống đã chuyển về chế độ Local-First mặc định.",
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
  const processingDocs = documents.filter(
    (d) => d.status !== "ready" && d.status !== "failed",
  ).length

  const checkBackend = async () => {
    setChecking(true)
    try {
      const s = await fetchSystemStatus()
      setStatus(s)
      toast({
        title: s.backendOnline ? "Đã kết nối Backend" : "Đang dùng dữ liệu mô phỏng",
        description: s.message,
        tone: s.backendOnline ? "success" : "warning",
      })
    } catch {
      setStatus({
        ...currentStatus,
        backendOnline: false,
        usingMock: true,
        message: "Không kết nối được http://localhost:8000",
      })
      toast({ title: "Không kết nối được Backend", tone: "error" })
    } finally {
      setChecking(false)
    }
  }

  const handleChangeHardwareProfile = async (mode: HardwareProfileMode) => {
    if (!currentStatus.backendOnline) {
      toast({
        title: "Cần kết nối Backend",
        description: "Hãy khởi động máy chủ Backend để lưu cấu hình hiệu năng.",
        tone: "warning",
      })
      return
    }
    setSavingHwProfile(true)
    try {
      const res = await updateHardwareProfileApi(mode)
      if (res.hardwareProfile) {
        setStatus({
          ...currentStatus,
          hardwareProfile: res.hardwareProfile,
        })
      }
      toast({
        title: "Đã cập nhật hồ sơ hiệu năng",
        description: res.message,
        tone: "success",
      })
    } catch (err) {
      toast({
        title: "Không thể cập nhật hồ sơ hiệu năng",
        description: err instanceof Error ? err.message : String(err),
        tone: "error",
      })
    } finally {
      setSavingHwProfile(false)
    }
  }

  const handleFreeAiMemory = async () => {
    if (!currentStatus.backendOnline) {
      toast({
        title: "Cần kết nối Backend",
        description: "Máy chủ Backend chưa chạy.",
        tone: "warning",
      })
      return
    }
    setFreeingRam(true)
    try {
      const res = await freeSystemMemoryApi()
      if (res.hardwareProfile) {
        setStatus({
          ...currentStatus,
          hardwareProfile: res.hardwareProfile,
        })
      }
      toast({
        title: "Đã giải phóng RAM AI",
        description: res.message,
        tone: "success",
      })
    } catch (err) {
      toast({
        title: "Không thể giải phóng RAM",
        description: err instanceof Error ? err.message : String(err),
        tone: "error",
      })
    } finally {
      setFreeingRam(false)
    }
  }

  return (
    <div className="mx-auto max-w-[1040px] px-4 py-8 md:px-8">
      <PageHeader
        title="Cài đặt"
        description="Quản lý tuỳ chọn không gian làm việc, giao diện, mô hình AI, lưu trữ và quyền riêng tư."
      />

      <div className="flex flex-col gap-6 md:flex-row">
        {/* Sub-navigation bên trái */}
        <aside className="w-full shrink-0 md:w-52">
          <nav className="flex flex-row gap-1 overflow-x-auto pb-2 md:flex-col md:overflow-visible md:pb-0">
            {SECTIONS.map((sec) => {
              const Icon = sec.icon
              const isActive = activeSection === sec.id
              return (
                <button
                  key={sec.id}
                  type="button"
                  onClick={() => setSection(sec.id)}
                  className={`flex shrink-0 items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left text-[13px] transition-colors ${
                    isActive
                      ? "bg-bg-active font-medium text-ink"
                      : "text-muted hover:bg-bg-hover hover:text-ink"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  <span>{sec.label}</span>
                </button>
              )
            })}
          </nav>
        </aside>

        {/* Nội dung section */}
        <div className="min-w-0 flex-1 rounded-lg border border-line bg-bg p-5 md:p-6">
          {activeSection === "account" && (
            <div className="space-y-6">
              <div>
                <h2 className="text-base font-semibold text-ink">Hồ sơ cá nhân &amp; Tài khoản</h2>
                <p className="mt-0.5 text-xs text-muted">
                  Quản lý thông tin họ tên, số điện thoại, đơn vị công tác/học tập và bảo mật mật khẩu.
                </p>
              </div>

              {!authenticated ? (
                <div className="rounded-lg border border-line bg-bg-secondary p-5">
                  <div className="text-sm font-medium text-ink">Bạn đang ở chế độ Khách (Chưa đăng nhập)</div>
                  <p className="mt-1 text-xs text-muted">
                    Đăng nhập hoặc đăng ký tài khoản để lưu trữ thông tin cá nhân, đồng bộ Workspace và tài liệu trên cơ sở dữ liệu SQLite.
                  </p>
                  <div className="mt-4 flex flex-wrap gap-2.5">
                    <Button size="sm" onClick={() => navigate("/login")}>
                      Đăng nhập
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => navigate("/login?mode=register")}>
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
                    <div className="flex items-center gap-3.5 rounded-lg border border-line bg-bg-secondary p-3.5">
                      <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-[#0F766E] text-sm font-bold text-white">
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

                    <div className="flex items-center justify-between pt-2">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={async () => {
                          const revoked = await logout()
                          navigate("/login")
                          if (!revoked) toast({ title: "Chưa thu hồi được phiên trên máy chủ", tone: "warning" })
                        }}
                      >
                        Đăng xuất tài khoản
                      </Button>
                      <Button type="submit" size="sm" loading={savingProfile}>
                        Lưu thay đổi hồ sơ
                      </Button>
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
                        const msg = await changePassword(currentPassword, newPassword)
                        setCurrentPassword("")
                        setNewPassword("")
                        setConfirmNewPassword("")
                        toast({ title: msg, tone: "success" })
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
                    <div className="flex items-center gap-2">
                      <KeyRound className="h-4 w-4 text-muted" />
                      <h3 className="text-sm font-semibold text-ink">Đổi mật khẩu bảo mật</h3>
                    </div>

                    <div className="grid gap-3.5 sm:grid-cols-3">
                      <FormField label="Mật khẩu hiện tại">
                        <Input
                          type="password"
                          required
                          value={currentPassword}
                          onChange={(e) => setCurrentPassword(e.target.value)}
                          placeholder="••••••••"
                        />
                      </FormField>
                      <FormField label="Mật khẩu mới (≥ 8 ký tự)">
                        <Input
                          type="password"
                          required
                          minLength={8}
                          value={newPassword}
                          onChange={(e) => setNewPassword(e.target.value)}
                          placeholder="••••••••"
                        />
                      </FormField>
                      <FormField label="Xác nhận mật khẩu mới">
                        <Input
                          type="password"
                          required
                          minLength={8}
                          value={confirmNewPassword}
                          onChange={(e) => setConfirmNewPassword(e.target.value)}
                          placeholder="••••••••"
                        />
                      </FormField>
                    </div>

                    <div className="flex justify-end">
                      <Button type="submit" variant="outline" size="sm" loading={savingPassword}>
                        Cập nhật mật khẩu
                      </Button>
                    </div>
                  </form>
                </>
              )}
            </div>
          )}

          {activeSection === "general" && (
            <div className="space-y-6">
              <div>
                <h2 className="text-base font-semibold text-ink">Cài đặt chung (General)</h2>
                <p className="mt-0.5 text-xs text-muted">
                  Cấu hình không gian làm việc mặc định, ngôn ngữ hiển thị và chế độ AI khởi đầu.
                </p>
              </div>

              <div className="space-y-4 border-t border-line pt-4">
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-ink">
                    Workspace đang làm việc
                  </label>
                  <Select
                    value={currentWorkspaceId}
                    onChange={(e) => {
                      setCurrentWorkspace(e.target.value)
                      toast({ title: "Đã chuyển workspace mặc định", tone: "success" })
                    }}
                  >
                    {workspaces.map((w) => (
                      <option key={w.id} value={w.id}>
                        {w.name}
                      </option>
                    ))}
                  </Select>
                </div>

                <div>
                  <label className="mb-1.5 block text-xs font-medium text-ink">
                    Ngôn ngữ giao diện
                  </label>
                  <Select
                    value={language}
                    onChange={(e) => {
                      updateSettings({ language: e.target.value as "vi" | "en" })
                      toast({ title: "Đã lưu tuỳ chọn ngôn ngữ", tone: "success" })
                    }}
                  >
                    <option value="vi">Tiếng Việt</option>
                    <option value="en">English (Nhãn hệ thống chính hiện ưu tiên Tiếng Việt)</option>
                  </Select>
                </div>

                <div>
                  <label className="mb-1.5 block text-xs font-medium text-ink">
                    Chế độ AI mặc định khi mở phiên hỏi đáp
                  </label>
                  <Select
                    value={defaultAiMode}
                    onChange={(e) => {
                      const mode = e.target.value as AIMode
                      updateSettings({ defaultAiMode: mode })
                      setAiMode(mode)
                      toast({ title: `Đã đặt chế độ mặc định: ${mode.toUpperCase()}`, tone: "success" })
                    }}
                  >
                    <option value="auto">Auto — Tự chọn nguồn phù hợp</option>
                    <option value="local">Local — Chỉ truy xuất tài liệu nội bộ</option>
                    <option value="web">Web — Kết hợp tìm kiếm Web</option>
                    <option value="hybrid">Hybrid — Kết hợp Local RAG + Web</option>
                  </Select>
                </div>
              </div>
            </div>
          )}

          {activeSection === "appearance" && (
            <div className="space-y-6">
              <div>
                <h2 className="text-base font-semibold text-ink">Giao diện (Appearance)</h2>
                <p className="mt-0.5 text-xs text-muted">
                  Tùy chỉnh chế độ Sáng / Tối theo phong cách Notion-inspired Minimal Workspace.
                </p>
              </div>

              <div className="space-y-4 border-t border-line pt-4">
                <div className="grid gap-3 sm:grid-cols-2">
                  <button
                    type="button"
                    onClick={() => setTheme("light")}
                    className={`flex items-center gap-3 rounded-lg border p-3.5 text-left transition-colors ${
                      theme === "light"
                        ? "border-ink bg-bg-secondary"
                        : "border-line hover:bg-bg-hover"
                    }`}
                  >
                    <Sun className="h-4 w-4 text-ink" />
                    <div>
                      <div className="text-sm font-medium text-ink">Light Mode</div>
                      <div className="text-xs text-muted">Nền sáng #FFFFFF, chữ #191919</div>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setTheme("dark")}
                    className={`flex items-center gap-3 rounded-lg border p-3.5 text-left transition-colors ${
                      theme === "dark"
                        ? "border-ink bg-bg-secondary"
                        : "border-line hover:bg-bg-hover"
                    }`}
                  >
                    <Moon className="h-4 w-4 text-ink" />
                    <div>
                      <div className="text-sm font-medium text-ink">Dark Mode</div>
                      <div className="text-xs text-muted">Nền tối dịu mắt #191919</div>
                    </div>
                  </button>
                </div>

                <div className="flex items-center justify-between rounded-md border border-line bg-bg-secondary/40 px-3.5 py-2.5">
                  <div>
                    <div className="text-xs font-medium text-ink">Design System & UI Tokens</div>
                    <div className="text-[11px] text-muted">
                      Xem bảng màu trung tính, typography và các component chuẩn hóa.
                    </div>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    leftIcon={<Palette className="h-3.5 w-3.5" />}
                    onClick={() => navigate("/design-system")}
                  >
                    Mở Preview
                  </Button>
                </div>
              </div>
            </div>
          )}

          {activeSection === "models" && (
            <div className="space-y-6">
              <div>
                <h2 className="text-base font-semibold text-ink">Mô hình AI (AI Models)</h2>
                <p className="mt-0.5 text-xs text-muted">
                  Phân biệt rõ cấu hình lưu trên giao diện và trạng thái thực thi thực tế từ Backend / Ollama.
                </p>
              </div>

              <div className="grid gap-2.5 border-t border-line pt-4 sm:grid-cols-3">
                <div className="rounded-md border border-line bg-bg-secondary/40 p-3">
                  <div className="text-[11px] text-muted">Model chọn trên UI</div>
                  <div className="mt-0.5 font-mono text-xs font-semibold text-ink">
                    {localLlmModel || "Chưa đặt"}
                  </div>
                </div>
                <div className="rounded-md border border-line bg-bg-secondary/40 p-3">
                  <div className="text-[11px] text-muted">Embedding cấu hình</div>
                  <div className="mt-0.5 font-mono text-xs font-semibold text-ink">
                    {embeddingModel || "Chưa đặt"}
                  </div>
                </div>
                <div className="rounded-md border border-line bg-bg-secondary/40 p-3">
                  <div className="text-[11px] text-muted">Trạng thái Runtime thực tế</div>
                  <div className="mt-1">
                    {currentStatus.backendOnline && currentStatus.ollamaRunning ? (
                      <Badge tone="success">Connected · Đang chạy</Badge>
                    ) : currentStatus.backendOnline ? (
                      <Badge tone="warning">Not configured trên Server</Badge>
                    ) : (
                      <Badge tone="neutral">Disconnected · Mock fallback</Badge>
                    )}
                  </div>
                </div>
              </div>

              <div className="space-y-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-ink">
                    Tên mô hình Local LLM (Ollama)
                  </label>
                  <Input
                    value={localLlmModel}
                    onChange={(e) => updateSettings({ localLlmModel: e.target.value })}
                    placeholder="Ví dụ: qwen2.5:7b, llama3.1:8b"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-ink">
                    Mô hình Embedding
                  </label>
                  <Input
                    value={embeddingModel}
                    onChange={(e) => updateSettings({ embeddingModel: e.target.value })}
                    placeholder="Ví dụ: bge-m3, nomic-embed-text"
                  />
                </div>
                <p className="text-[11px] text-muted">
                  Lưu ý: Thay đổi tại đây được lưu vào cấu hình client. Để thực thi suy luận thật, dịch vụ Backend và Ollama cần đang chạy với model tương ứng.
                </p>
              </div>

              {/* Hybrid BYOK Cloud API Card */}
              <div className="space-y-4 border-t border-line pt-5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex items-start gap-2.5">
                    <Cloud className="mt-0.5 h-4 w-4 shrink-0 text-ink" />
                    <div>
                      <h3 className="text-sm font-semibold text-ink">
                        Hybrid Cloud API (BYOK — Bring Your Own Key)
                      </h3>
                      <p className="mt-0.5 text-xs text-muted">
                        Tùy chọn kết nối API Key cá nhân (Google Gemini hoặc OpenAI-compatible) để tăng tốc suy luận. Mặc định hệ thống vẫn chạy Local-First qua Ollama.
                      </p>
                    </div>
                  </div>
                  <Badge tone={cloudEnabled && cloudHasApiKey ? "success" : "neutral"}>
                    {cloudEnabled && cloudHasApiKey
                      ? `Cloud Active · ${cloudProvider === "gemini" ? "Gemini" : "OpenAI"}`
                      : "Local-First (Mặc định)"}
                  </Badge>
                </div>

                {!authenticated ? (
                  <div className="rounded-md border border-line bg-bg-secondary/40 p-3.5 text-xs text-muted">
                    Đăng nhập tài khoản để lưu và quản lý cấu hình BYOK Cloud API trên Backend cục bộ.
                  </div>
                ) : (
                  <form
                    onSubmit={(e) => void handleSaveCloudConfig(e)}
                    className="space-y-4 rounded-lg border border-line bg-bg-secondary/30 p-4"
                  >
                    <label className="flex cursor-pointer items-start gap-3 rounded-md border border-line bg-bg p-3 hover:bg-bg-hover">
                      <input
                        type="checkbox"
                        checked={cloudEnabled}
                        disabled={loadingCloudConfig || savingCloudConfig}
                        onChange={(e) => setCloudEnabled(e.target.checked)}
                        className="mt-0.5"
                      />
                      <div>
                        <div className="text-xs font-medium text-ink">
                          Bật chế độ Hybrid BYOK Cloud API
                        </div>
                        <div className="mt-0.5 text-[11px] text-muted">
                          Khi bật và có API Key hợp lệ, Chat RAG sẽ ưu tiên gọi Cloud API; nếu gặp lỗi mạng hoặc hết hạn mức sẽ tự động chuyển về Local Ollama.
                        </div>
                      </div>
                    </label>

                    <div className="grid gap-3.5 sm:grid-cols-2">
                      <FormField label="Nhà cung cấp (Provider)">
                        <Select
                          value={cloudProvider}
                          disabled={loadingCloudConfig || savingCloudConfig}
                          onChange={(e) =>
                            handleCloudProviderChange(e.target.value as CloudByokProvider)
                          }
                        >
                          <option value="gemini">Google Gemini (AI Studio)</option>
                          <option value="openai">
                            OpenAI-compatible (OpenAI / Groq / OpenRouter / DeepSeek)
                          </option>
                        </Select>
                      </FormField>

                      <FormField label="Tên Model Cloud">
                        <Input
                          value={cloudModel}
                          disabled={loadingCloudConfig || savingCloudConfig}
                          onChange={(e) => setCloudModel(e.target.value)}
                          placeholder={
                            cloudProvider === "gemini"
                              ? "gemini-2.5-flash"
                              : "gpt-4o-mini"
                          }
                        />
                      </FormField>
                    </div>

                    {cloudProvider === "openai" && (
                      <FormField label="Base URL (Tùy chọn cho OpenAI-compatible)">
                        <Input
                          value={cloudBaseUrl}
                          disabled={loadingCloudConfig || savingCloudConfig}
                          onChange={(e) => setCloudBaseUrl(e.target.value)}
                          placeholder="https://api.openai.com/v1 (hoặc https://api.groq.com/openai/v1)"
                        />
                      </FormField>
                    )}

                    <FormField
                      label={
                        endpointChanged
                          ? "API Key mới (Bắt buộc nhập lại khi đổi Provider / Base URL)"
                          : cloudHasApiKey
                            ? `API Key (Đã lưu: ${cloudMaskedKey} — để trống nếu giữ nguyên)`
                            : "API Key"
                      }
                    >
                      <div className="relative flex items-center gap-2">
                        <Input
                          type={showCloudApiKey ? "text" : "password"}
                          value={cloudApiKeyInput}
                          disabled={loadingCloudConfig || savingCloudConfig}
                          onChange={(e) => setCloudApiKeyInput(e.target.value)}
                          placeholder={
                            endpointChanged
                              ? "Nhập API Key cho Provider / Base URL mới..."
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
                        >
                          {showCloudApiKey ? (
                            <EyeOff className="h-3.5 w-3.5" />
                          ) : (
                            <Eye className="h-3.5 w-3.5" />
                          )}
                        </Button>
                      </div>
                      {endpointChanged && !cloudApiKeyInput.trim() && (
                        <p className="mt-1 text-[11px] text-amber-600">
                          Lưu ý bảo mật: API Key của cấu hình cũ sẽ bị xóa khi chuyển Provider hoặc Base URL để tránh rò rỉ khóa sang endpoint mới.
                        </p>
                      )}
                    </FormField>

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                      <div className="text-[11px] text-muted">
                        Khóa API chỉ lưu cục bộ trong SQLite trên máy bạn, không gửi về bên thứ ba ngoài nhà cung cấp đã chọn.
                      </div>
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
                        <Button
                          type="submit"
                          size="sm"
                          loading={savingCloudConfig}
                          disabled={loadingCloudConfig}
                        >
                          Lưu cấu hình Cloud
                        </Button>
                      </div>
                    </div>
                  </form>
                )}
              </div>

              <div className="space-y-3 border-t border-line pt-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
                      <Zap className="h-4 w-4 text-[#087F73]" />
                      <span>Hồ sơ Hiệu năng & Tối ưu Máy yếu</span>
                    </h3>
                    <p className="mt-0.5 text-xs text-muted">
                      Điều chỉnh tự động bộ nhớ đệm Vector, Reranker và ngân sách ngữ cảnh phù hợp phần cứng máy.
                    </p>
                  </div>
                  {currentStatus.hardwareProfile ? (
                    <Badge tone="success">
                      Đang áp dụng: {currentStatus.hardwareProfile.activeLabel}
                    </Badge>
                  ) : null}
                </div>

                {currentStatus.hardwareProfile ? (
                  <>
                    <div className="grid gap-2.5 sm:grid-cols-3">
                      <div className="rounded-md border border-line bg-bg-secondary/40 p-2.5 text-xs">
                        <div className="text-[11px] text-muted">CPU</div>
                        <div className="mt-0.5 font-medium text-ink">
                          {currentStatus.hardwareProfile.specs.cpuCount} luồng xử lý
                        </div>
                      </div>
                      <div className="rounded-md border border-line bg-bg-secondary/40 p-2.5 text-xs">
                        <div className="text-[11px] text-muted">RAM hệ thống</div>
                        <div className="mt-0.5 font-medium text-ink">
                          {currentStatus.hardwareProfile.specs.totalRamGb} GB (trống{" "}
                          {currentStatus.hardwareProfile.specs.availableRamGb} GB)
                        </div>
                      </div>
                      <div className="rounded-md border border-line bg-bg-secondary/40 p-2.5 text-xs">
                        <div className="text-[11px] text-muted">GPU VRAM</div>
                        <div className="mt-0.5 font-medium text-ink">
                          {currentStatus.hardwareProfile.specs.gpuName
                            ? `${currentStatus.hardwareProfile.specs.gpuName} (${currentStatus.hardwareProfile.specs.gpuVramMb} MiB)`
                            : "Chỉ CPU / iGPU"}
                        </div>
                      </div>
                    </div>

                    <div className="grid gap-2 sm:grid-cols-4">
                      {(
                        [
                          {
                            id: "auto",
                            title: "Tự động",
                            desc: `Khuyên dùng (${currentStatus.hardwareProfile.recommendedId})`,
                          },
                          {
                            id: "eco",
                            title: "Eco · Máy yếu",
                            desc: "FTS5 nhanh, tắt Rerank nặng",
                          },
                          {
                            id: "balanced",
                            title: "Cân bằng",
                            desc: "Hybrid + Vector Cache",
                          },
                          {
                            id: "performance",
                            title: "Hiệu năng cao",
                            desc: "Rerank tối đa & Suy luận sâu",
                          },
                        ] as { id: HardwareProfileMode; title: string; desc: string }[]
                      ).map((opt) => {
                        const selected = currentStatus.hardwareProfile?.selectedMode === opt.id
                        return (
                          <button
                            key={opt.id}
                            type="button"
                            disabled={savingHwProfile}
                            onClick={() => void handleChangeHardwareProfile(opt.id)}
                            className={`rounded-lg border p-2.5 text-left text-xs transition ${
                              selected
                                ? "border-[#087F73] bg-[#087F73]/10 text-[#087F73]"
                                : "border-line bg-white hover:border-[#087F73]/60 hover:bg-bg-hover"
                            }`}
                          >
                            <div className="flex items-center gap-1.5 font-semibold">
                              <Cpu className="h-3.5 w-3.5 shrink-0" />
                              <span>{opt.title}</span>
                            </div>
                            <div className="mt-1 text-[11px] text-muted">{opt.desc}</div>
                          </button>
                        )
                      })}
                    </div>

                    {currentStatus.hardwareProfile.memoryStatus ? (() => {
                      const ms = currentStatus.hardwareProfile.memoryStatus
                      const clampedPct = Math.max(0, Math.min(100, Math.round(ms.usedPercent)))
                      const pressureTone =
                        ms.pressure === "low"
                          ? "warning"
                          : ms.pressure === "abundant"
                            ? "success"
                            : "neutral"
                      const pressureLabel =
                        ms.pressure === "low"
                          ? `RAM thấp (< ${ms.lowRamThresholdGb} GB) · Tự giải phóng BGE-M3`
                          : ms.pressure === "abundant"
                            ? "RAM dồi dào · Giữ Ollama lâu"
                            : "Ổn định · Điều phối cân bằng"
                      return (
                        <div className="space-y-3 rounded-lg border border-line bg-bg-secondary/30 p-3.5 text-xs">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="font-semibold text-ink">
                              Điều phối vòng đời RAM / VRAM (Memory Coordinator)
                            </div>
                            <Badge tone={pressureTone}>{pressureLabel}</Badge>
                          </div>

                          <div>
                            <div className="mb-1 flex items-center justify-between text-[11px] text-muted">
                              <span>
                                Đã dùng {ms.usedRamGb} / {ms.totalRamGb} GB ({clampedPct}%)
                              </span>
                              <span className="font-medium text-ink">
                                Còn trống {ms.availableRamGb} GB
                              </span>
                            </div>
                            <div className="h-2 w-full overflow-hidden rounded-full bg-line/70">
                              <div
                                className={`h-full rounded-full transition-all ${
                                  ms.pressure === "low"
                                    ? "bg-amber-500"
                                    : ms.pressure === "abundant"
                                      ? "bg-emerald-600"
                                      : "bg-[#087F73]"
                                }`}
                                style={{ width: `${clampedPct}%` }}
                              />
                            </div>
                          </div>

                          <div className="grid gap-2 sm:grid-cols-3">
                            <div className="rounded-md border border-line bg-bg px-2.5 py-2">
                              <div className="text-[11px] text-muted">BGE-M3 Embedding</div>
                              <div className="mt-1">
                                <Badge tone={ms.embeddingLoaded ? "warning" : "success"}>
                                  {ms.embeddingLoaded ? "Đang nạp trong RAM" : "Đã giải phóng"}
                                </Badge>
                              </div>
                            </div>
                            <div className="rounded-md border border-line bg-bg px-2.5 py-2">
                              <div className="text-[11px] text-muted">Cross-Encoder Reranker</div>
                              <div className="mt-1">
                                <Badge tone={ms.rerankerLoaded ? "warning" : "success"}>
                                  {ms.rerankerLoaded ? "Đang nạp trong RAM" : "Đã giải phóng"}
                                </Badge>
                              </div>
                            </div>
                            <div className="rounded-md border border-line bg-bg px-2.5 py-2">
                              <div className="text-[11px] text-muted">Ollama keep_alive (tự động)</div>
                              <div className="mt-1 flex items-center gap-2 font-mono text-xs font-semibold text-ink">
                                <span>{ms.recommendedKeepAlive}</span>
                                {ms.autoEvictCount > 0 ? (
                                  <span className="font-sans text-[11px] font-normal text-muted">
                                    · {ms.autoEvictCount} lần tự giải phóng
                                  </span>
                                ) : null}
                              </div>
                            </div>
                          </div>
                        </div>
                      )
                    })() : null}

                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line bg-bg-secondary/30 px-3 py-2.5 text-xs">
                      <span className="text-muted">
                        Khi RAM trống dưới {currentStatus.hardwareProfile.memoryStatus?.lowRamThresholdGb ?? 4.5} GB, hệ thống chủ động giải phóng BGE-M3 sau lúc lập chỉ mục và trước khi gọi Ollama, đồng thời hạ <code>keep_alive</code> xuống <code>2m</code>.
                      </span>
                      <div className="flex items-center gap-2">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          loading={checking}
                          leftIcon={<Activity className="h-3.5 w-3.5" />}
                          onClick={() => void checkBackend()}
                        >
                          Làm mới
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          loading={freeingRam}
                          leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
                          onClick={() => void handleFreeAiMemory()}
                        >
                          Giải phóng RAM AI ngay
                        </Button>
                      </div>
                    </div>
                  </>
                ) : (
                  <div className="rounded-md border border-line bg-bg-secondary/40 p-3 text-xs text-muted">
                    Kết nối Backend để xem thông số phần cứng đo được và cấu hình chế độ Eco / Balanced / Performance.
                  </div>
                )}
              </div>
            </div>
          )}

          {activeSection === "storage" && (
            <div className="space-y-6">
              <div>
                <h2 className="text-base font-semibold text-ink">
                  Lưu trữ & Chỉ mục (Storage & Indexing)
                </h2>
                <p className="mt-0.5 text-xs text-muted">
                  Thống kê tài liệu trong kho tri thức và phân biệt nơi lưu trữ dữ liệu hiện tại.
                </p>
              </div>

              <div className="grid grid-cols-2 gap-2.5 border-t border-line pt-4 sm:grid-cols-4">
                <div className="rounded-md border border-line p-3">
                  <div className="text-[11px] text-muted">Sẵn sàng truy xuất</div>
                  <div className="mt-0.5 text-base font-semibold text-ink">{readyDocs}</div>
                </div>
                <div className="rounded-md border border-line p-3">
                  <div className="text-[11px] text-muted">Đang xử lý / Chờ</div>
                  <div className="mt-0.5 text-base font-semibold text-ink">{processingDocs}</div>
                </div>
                <div className="rounded-md border border-line p-3">
                  <div className="text-[11px] text-muted">Lỗi chỉ mục</div>
                  <div className="mt-0.5 text-base font-semibold text-ink">{failedDocs}</div>
                </div>
                <div className="rounded-md border border-line p-3">
                  <div className="text-[11px] text-muted">Ghi chú & Hội thoại</div>
                  <div className="mt-0.5 text-base font-semibold text-ink">
                    {notes.length} · {conversations.length}
                  </div>
                </div>
              </div>

              <div className="space-y-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-ink">Vector Database</label>
                  <Input
                    value={vectorDb}
                    onChange={(e) => updateSettings({ vectorDb: e.target.value })}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-ink">
                    Đường dẫn thư mục dữ liệu (cấu hình mục tiêu cho Backend)
                  </label>
                  <Input
                    value={storagePath}
                    onChange={(e) => updateSettings({ storagePath: e.target.value })}
                  />
                </div>
              </div>

              <div className="rounded-md border border-line bg-bg-secondary/40 p-3 text-xs text-muted">
                <span className="font-medium text-ink">Phân biệt phạm vi lưu trữ: </span>
                Khi chưa kết nối Backend ({currentStatus.usingMock ? "đang ở chế độ Mock/LocalStorage" : "đã kết nối"}), mọi thay đổi về workspace, tài liệu tải lên từ trình duyệt, ghi chú và câu hỏi ôn tập được lưu trong <code>localStorage</code> của trình duyệt chứ chưa ghi xuống đĩa cứng máy chủ hay đánh chỉ mục vector thực.
              </div>
            </div>
          )}

          {activeSection === "privacy" && (
            <div className="space-y-6">
              <div>
                <h2 className="text-base font-semibold text-ink">Quyền riêng tư (Privacy)</h2>
                <p className="mt-0.5 text-xs text-muted">
                  Kiểm soát việc kết nối ra bên ngoài và quản lý dữ liệu lưu trên trình duyệt của bạn.
                </p>
              </div>

              <div className="space-y-3 border-t border-line pt-4">
                <label className="flex cursor-pointer items-start gap-3 rounded-md border border-line p-3.5 hover:bg-bg-hover">
                  <input
                    type="checkbox"
                    checked={webSearchEnabled}
                    onChange={(e) => updateSettings({ webSearchEnabled: e.target.checked })}
                    className="mt-0.5"
                  />
                  <div>
                    <div className="text-xs font-medium text-ink">
                      Cho phép sử dụng chế độ tìm kiếm Web (Web / Hybrid)
                    </div>
                    <div className="mt-0.5 text-[11px] text-muted">
                      Khi tắt, AI Chat sẽ chỉ cho phép truy vấn cục bộ (Local) và chặn các yêu cầu chọn chế độ Web hoặc Hybrid.
                    </div>
                  </div>
                </label>

                <label className="flex cursor-pointer items-start gap-3 rounded-md border border-line p-3.5 hover:bg-bg-hover">
                  <input
                    type="checkbox"
                    checked={confirmBeforeExternal}
                    onChange={(e) => updateSettings({ confirmBeforeExternal: e.target.checked })}
                    className="mt-0.5"
                  />
                  <div>
                    <div className="text-xs font-medium text-ink">
                      Hiển thị cảnh báo khi truy vấn có thể gửi ra ngoài
                    </div>
                    <div className="mt-0.5 text-[11px] text-muted">
                      Nhắc người dùng trên giao diện chat khi đang chọn chế độ kết hợp tìm kiếm bên ngoài.
                    </div>
                  </div>
                </label>
              </div>

              <div className="border-t border-line pt-4">
                <h3 className="text-xs font-semibold text-ink">Khôi phục / Xóa dữ liệu trình duyệt</h3>
                <p className="mt-1 text-xs text-muted">
                  Xóa toàn bộ thay đổi đã lưu trong <code>localStorage</code> trên trình duyệt này và khôi phục bộ dữ liệu mẫu ban đầu. Thao tác này không xóa dữ liệu trên máy chủ nếu có.
                </p>
                <div className="mt-3">
                  <Button
                    variant="danger"
                    size="sm"
                    leftIcon={<Trash2 className="h-3.5 w-3.5" />}
                    onClick={() => setConfirmResetOpen(true)}
                  >
                    Xóa thay đổi & khôi phục dữ liệu mẫu
                  </Button>
                </div>
              </div>
            </div>
          )}

          {activeSection === "status" && (
            <div className="space-y-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold text-ink">
                    Trạng thái hệ thống (System Status)
                  </h2>
                  <p className="mt-0.5 text-xs text-muted">
                    Hiển thị trung thực trạng thái kết nối thực tế giữa Frontend và các dịch vụ Backend.
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  loading={checking}
                  leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
                  onClick={() => void checkBackend()}
                >
                  Kiểm tra lại
                </Button>
              </div>

              <div className="divide-y divide-line rounded-md border border-line">
                <div className="flex items-center justify-between px-4 py-3 text-xs">
                  <div>
                    <div className="font-medium text-ink">Backend API (FastAPI)</div>
                    <div className="text-[11px] text-muted">Endpoint: http://localhost:8000</div>
                  </div>
                  <Badge tone={currentStatus.backendOnline ? "success" : "neutral"}>
                    {currentStatus.backendOnline ? "Connected" : "Disconnected"}
                  </Badge>
                </div>

                <div className="flex items-center justify-between px-4 py-3 text-xs">
                  <div>
                    <div className="font-medium text-ink">Local LLM Runtime (Ollama)</div>
                    <div className="text-[11px] text-muted">Model cấu hình: {localLlmModel}</div>
                  </div>
                  <Badge
                    tone={
                      currentStatus.backendOnline && currentStatus.ollamaRunning
                        ? "success"
                        : "neutral"
                    }
                  >
                    {currentStatus.backendOnline
                      ? currentStatus.ollamaRunning
                        ? "Connected"
                        : "Not configured"
                      : "Unknown (Backend offline)"}
                  </Badge>
                </div>

                <div className="flex items-center justify-between px-4 py-3 text-xs">
                  <div>
                    <div className="font-medium text-ink">Vector Index & RAG Pipeline</div>
                    <div className="text-[11px] text-muted">
                      Engine cấu hình: {vectorDb} · {embeddingModel}
                    </div>
                  </div>
                  <Badge
                    tone={
                      currentStatus.backendOnline && !currentStatus.usingMock
                        ? "success"
                        : "warning"
                    }
                  >
                    {currentStatus.backendOnline && !currentStatus.usingMock
                      ? "Connected"
                      : "Mock data"}
                  </Badge>
                </div>

                {currentStatus.hardwareProfile?.memoryStatus ? (
                  <div className="flex items-center justify-between px-4 py-3 text-xs">
                    <div>
                      <div className="font-medium text-ink">Điều phối RAM / VRAM AI</div>
                      <div className="text-[11px] text-muted">
                        RAM trống {currentStatus.hardwareProfile.memoryStatus.availableRamGb} /{" "}
                        {currentStatus.hardwareProfile.memoryStatus.totalRamGb} GB · keep_alive:{" "}
                        {currentStatus.hardwareProfile.memoryStatus.recommendedKeepAlive} · BGE-M3:{" "}
                        {currentStatus.hardwareProfile.memoryStatus.embeddingLoaded
                          ? "Đang nạp"
                          : "Đã giải phóng"}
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
                        ? "RAM thấp · Tự giải phóng"
                        : currentStatus.hardwareProfile.memoryStatus.pressure === "abundant"
                          ? "RAM dồi dào"
                          : "Ổn định"}
                    </Badge>
                  </div>
                ) : null}

                <div className="flex items-center justify-between px-4 py-3 text-xs">
                  <div>
                    <div className="font-medium text-ink">Nguồn dữ liệu hiển thị hiện tại</div>
                    <div className="text-[11px] text-muted">{currentStatus.message}</div>
                  </div>
                  <Badge tone={currentStatus.usingMock ? "warning" : "success"}>
                    {currentStatus.usingMock ? "Mock data + LocalStorage" : "Live Backend"}
                  </Badge>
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

      <ConfirmDialog
        open={confirmResetOpen}
        title="Khôi phục dữ liệu mẫu?"
        description="Toàn bộ workspace, tài liệu, ghi chú, hội thoại và nghiên cứu bạn đã chỉnh sửa trên trình duyệt sẽ được đặt lại về dữ liệu mẫu ban đầu."
        confirmLabel="Khôi phục"
        onClose={() => setConfirmResetOpen(false)}
        onConfirm={() => {
          clearLocalData()
          setConfirmResetOpen(false)
        }}
      />
    </div>
  )
}
