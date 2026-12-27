import { useState } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { AppHeader } from "@/components/layout/Header"
import { Dialog } from "@/components/ui/dialog"
import { DropdownMenu, DropdownMenuItem } from "@/components/ui/dropdown-menu"
import { LoginPage } from "@/features/auth/LoginPage"
import { downloadExtractedText } from "@/features/documents/document-utils"
import { WorkspaceHubPage } from "@/features/workspaces/WorkspaceHubPage"
import { useAppStore } from "@/store/app-store"
import type { KnowledgeDocument, Workspace } from "@/types"
import { downloadExportedDocument } from "@/utils/export-document"

const wsSample: Workspace = {
  id: "ws_a11y",
  name: "Không gian A11y",
  description: "Mô tả ngắn",
  createdAt: "2026-12-27T00:00:00Z",
  updatedAt: "2026-12-27T00:00:00Z",
}

const docSample: KnowledgeDocument = {
  id: "doc_exp",
  workspaceId: "ws_a11y",
  notebookId: null,
  fileName: "tai-lieu.txt",
  fileType: "txt",
  fileSize: 120,
  status: "ready",
  createdAt: "2026-12-27T00:00:00Z",
  totalChunks: 1,
  pageCount: 1,
  extractedText: "Nội dung trích xuất đầy đủ",
}

describe("Issue #68: Deferred ObjectURL revoke, live Ollama badge & A11y improvements", () => {
  beforeEach(() => {
    useAppStore.setState({
      workspaces: [wsSample],
      currentWorkspaceId: "ws_a11y",
      documents: [docSample],
      conversations: [],
      toasts: [],
      status: {
        backendOnline: false,
        ollamaRunning: false,
        ollamaModels: [],
        internetOnline: true,
        usingMock: true,
        message: "Offline",
      },
    })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it("defers URL.revokeObjectURL by 1000ms for both downloadExportedDocument and downloadExtractedText", async () => {
    vi.useFakeTimers()
    const createSpy = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:mock-url")
    const revokeSpy = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {})
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})

    await downloadExportedDocument({
      title: "Báo cáo",
      content: "Nội dung Markdown",
      format: "md",
    })
    expect(createSpy).toHaveBeenCalledTimes(1)
    expect(clickSpy).toHaveBeenCalledTimes(1)
    expect(revokeSpy).not.toHaveBeenCalled()

    vi.advanceTimersByTime(1000)
    expect(revokeSpy).toHaveBeenCalledWith("blob:mock-url")

    revokeSpy.mockClear()
    expect(downloadExtractedText(docSample)).toBe(true)
    expect(revokeSpy).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1000)
    expect(revokeSpy).toHaveBeenCalledWith("blob:mock-url")
  })

  it("reflects real backendOnline/ollamaRunning status in Header and WorkspaceHubPage badges", () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, enabled: false } },
    })
    const { rerender } = render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AppHeader />
          <WorkspaceHubPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    const offlineEls = document.querySelectorAll("[data-ollama-state='offline']")
    expect(offlineEls.length).toBe(2)

    useAppStore.setState({
      status: {
        backendOnline: true,
        ollamaRunning: false,
        ollamaModels: [],
        internetOnline: true,
        usingMock: false,
        message: "Ollama stopped",
      },
    })
    rerender(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AppHeader />
          <WorkspaceHubPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(document.querySelectorAll("[data-ollama-state='degraded']").length).toBe(2)

    useAppStore.setState({
      status: {
        backendOnline: true,
        ollamaRunning: true,
        ollamaModels: ["qwen2.5:3b"],
        internetOnline: true,
        usingMock: false,
        message: "OK",
      },
    })
    rerender(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AppHeader />
          <WorkspaceHubPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(document.querySelectorAll("[data-ollama-state='online']").length).toBe(2)

    // P2: khi localLlmModel === "auto" và ollamaModels rỗng -> hiển thị "Tự động (Smart)" đồng nhất ở cả Header & Hub
    useAppStore.setState({
      localLlmModel: "auto",
      status: {
        backendOnline: true,
        ollamaRunning: true,
        ollamaModels: [],
        internetOnline: true,
        usingMock: false,
        message: "OK",
      },
    })
    rerender(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AppHeader />
          <WorkspaceHubPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(screen.getAllByText("Tự động (Smart)").length).toBe(2)
  })

  it("Dialog traps focus, sets type='button' on backdrop, closes on Escape and restores previous focus", () => {
    function DialogHarness() {
      const [open, setOpen] = useState(false)
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Mở hộp thoại
          </button>
          <Dialog
            open={open}
            title="Hộp thoại A11y"
            description="Mô tả hộp thoại"
            onClose={() => setOpen(false)}
          >
            <button type="button">Nút bên trong</button>
          </Dialog>
        </div>
      )
    }

    render(<DialogHarness />)
    const opener = screen.getByRole("button", { name: "Mở hộp thoại" })
    opener.focus()
    fireEvent.click(opener)

    const dialog = screen.getByRole("dialog", { name: "Hộp thoại A11y" })
    expect(dialog).toHaveAttribute("aria-modal", "true")
    expect(dialog).toHaveAttribute("aria-labelledby")
    expect(dialog).toHaveAttribute("aria-describedby")

    // Backdrop phải có type="button" và tabIndex=-1
    const backdrop = document.querySelector("button.absolute.inset-0")
    expect(backdrop).toHaveAttribute("type", "button")
    expect(backdrop).toHaveAttribute("tabindex", "-1")

    // Đóng bằng Escape -> khôi phục focus về nút mở ban đầu
    fireEvent.keyDown(window, { key: "Escape" })
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(document.activeElement).toBe(opener)
  })

  it("Dialog preserves autoFocus on inner Input and still restores focus to opener on Escape", () => {
    function AutoFocusDialogHarness() {
      const [open, setOpen] = useState(false)
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Đổi tên
          </button>
          <Dialog open={open} title="Đổi tên mục" onClose={() => setOpen(false)}>
            <input autoFocus aria-label="Tên mới" />
          </Dialog>
        </div>
      )
    }

    render(<AutoFocusDialogHarness />)
    const opener = screen.getByRole("button", { name: "Đổi tên" })
    opener.focus()
    fireEvent.click(opener)

    const input = screen.getByLabelText("Tên mới")
    expect(document.activeElement).toBe(input)

    fireEvent.keyDown(window, { key: "Escape" })
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(document.activeElement).toBe(opener)
  })

  it("DropdownMenu exposes ARIA attributes, focuses first/last item on ArrowDown/ArrowUp from closed trigger, and restores focus on Escape", () => {
    render(
      <DropdownMenu trigger={<button type="button">Mở menu</button>}>
        <DropdownMenuItem onClick={vi.fn()}>Mục 1</DropdownMenuItem>
        <DropdownMenuItem onClick={vi.fn()}>Mục 2</DropdownMenuItem>
      </DropdownMenu>,
    )

    const trigger = screen.getByRole("button", { name: "Mở menu" })
    expect(trigger).toHaveAttribute("aria-haspopup", "menu")
    expect(trigger).toHaveAttribute("aria-expanded", "false")

    // Mở bằng ArrowDown từ trigger đóng -> tự focus vào item đầu tiên
    trigger.focus()
    fireEvent.keyDown(trigger, { key: "ArrowDown" })
    expect(trigger).toHaveAttribute("aria-expanded", "true")
    expect(screen.getByRole("menu")).toBeInTheDocument()
    expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "Mục 1" }))

    fireEvent.keyDown(window, { key: "ArrowDown" })
    expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "Mục 2" }))

    fireEvent.keyDown(window, { key: "Escape" })
    expect(screen.queryByRole("menu")).toBeNull()
    expect(document.activeElement).toBe(trigger)

    // Mở bằng ArrowUp từ trigger đóng -> tự focus vào item cuối cùng
    fireEvent.keyDown(trigger, { key: "ArrowUp" })
    expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "Mục 2" }))
  })

  it("WorkspaceHubPage cards avoid nested-interactive buttons and LoginPage password toggles are keyboard-accessible", () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, enabled: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <WorkspaceHubPage />
          <LoginPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    const wsCardButton = screen.getByRole("button", {
      name: "Mở không gian làm việc Không gian A11y",
    })
    expect(wsCardButton.tagName).toBe("BUTTON")
    // Không lồng nút tương tác bên trong nút mở card (WCAG 4.1.2)
    expect(wsCardButton.querySelectorAll("button").length).toBe(0)
    const article = wsCardButton.closest("article")
    expect(article).not.toBeNull()
    expect(article).not.toHaveAttribute("role", "button")
    expect(article).not.toHaveAttribute("tabindex")

    const togglePwdBtn = screen.getByRole("button", { name: "Hiện mật khẩu" })
    expect(togglePwdBtn).not.toHaveAttribute("tabindex", "-1")
    expect(togglePwdBtn).toHaveAttribute("aria-pressed", "false")
    fireEvent.click(togglePwdBtn)
    expect(screen.getByRole("button", { name: "Ẩn mật khẩu" })).toHaveAttribute(
      "aria-pressed",
      "true",
    )
  })
})
