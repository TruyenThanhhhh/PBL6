import { render, screen } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CitationPanel } from "@/features/chat/CitationPanel"
import { SourceViewerPage } from "@/features/source-viewer/SourceViewerPage"
import { uploadDocumentWithProgress } from "@/services/api/workspaces"
import {
  STORE_STORAGE_KEY,
  changePassword,
  clearSession,
  consumeOAuthTokenFromHash,
  getAuthToken,
  getStoredUser,
  logout,
  storeSession,
  updateProfile,
} from "@/services/auth-service"
import { mapBackendCitations, sendChatMessageService } from "@/services/chat-service"
import { useAppStore } from "@/store/app-store"
import type { Citation } from "@/types"
import { toSafeHttpUrl } from "@/utils/url"

function seedPrivateSessionForUserA() {
  storeSession({
    access_token: "token_user_a",
    token_type: "bearer",
    workspace_id: "ws_private_a",
    user: {
      id: "user_a",
      email: "a@example.com",
      name: "User A",
    },
  })
  useAppStore.setState({
    currentWorkspaceId: "ws_private_a",
    workspaces: [
      {
        id: "ws_private_a",
        name: "Confidential Workspace A",
        description: "Private data",
        createdAt: "2026-12-26T00:00:00Z",
        updatedAt: "2026-12-26T00:00:00Z",
      },
    ],
    documents: [
      {
        id: "doc_secret_a",
        workspaceId: "ws_private_a",
        notebookId: null,
        fileName: "secret-a.pdf",
        fileType: "pdf",
        fileSize: 1024,
        status: "ready",
        createdAt: "2026-12-26T00:00:00Z",
        totalChunks: 1,
        pageCount: 1,
        extractedText: "Secret text of user A",
      },
    ],
    conversations: [
      {
        id: "conv_a",
        workspaceId: "ws_private_a",
        title: "Private Chat A",
        createdAt: "2026-12-26T00:00:00Z",
        updatedAt: "2026-12-26T00:00:00Z",
        messages: [
          {
            id: "msg_a",
            role: "user",
            content: "Top secret salary data",
            createdAt: "2026-12-26T00:00:00Z",
          },
        ],
      },
    ],
    notes: [
      {
        id: "note_a",
        workspaceId: "ws_private_a",
        title: "Secret Note A",
        content: "Confidential note",
        tags: [],
        createdAt: "2026-12-26T00:00:00Z",
        updatedAt: "2026-12-26T00:00:00Z",
      },
    ],
  })
}

function expectSessionCompletelyCleared() {
  expect(getAuthToken()).toBeNull()
  expect(getStoredUser()).toBeNull()
  expect(localStorage.getItem("pbl6_access_token")).toBeNull()
  expect(localStorage.getItem("pbl6_auth_user")).toBeNull()
  expect(localStorage.getItem(STORE_STORAGE_KEY)).toBeNull()

  const state = useAppStore.getState()
  expect(state.currentWorkspaceId).toBe("")
  expect(state.workspaces).toEqual([])
  expect(state.documents).toEqual([])
  expect(state.conversations).toEqual([])
  expect(state.notes).toEqual([])
}

describe("Issue #62: XSS URL sanitization & session isolation", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    localStorage.clear()
    clearSession()
    window.history.replaceState(null, "", "/")
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  describe("toSafeHttpUrl", () => {
    it("allows valid http and https URLs", () => {
      expect(toSafeHttpUrl("https://example.org/docs?q=1#top")).toBe(
        "https://example.org/docs?q=1#top",
      )
      expect(toSafeHttpUrl("  http://localhost:8000/api  ")).toBe("http://localhost:8000/api")
    })

    it("rejects javascript:, data:, vbscript:, file:, control characters, and malformed URLs", () => {
      expect(toSafeHttpUrl("javascript:alert(document.domain)")).toBeNull()
      expect(toSafeHttpUrl("JAVASCRIPT:alert(1)")).toBeNull()
      expect(toSafeHttpUrl("java\tscript:alert(1)")).toBeNull()
      expect(toSafeHttpUrl("data:text/html,<script>alert(1)</script>")).toBeNull()
      expect(toSafeHttpUrl("vbscript:msgbox(1)")).toBeNull()
      expect(toSafeHttpUrl("file:///etc/passwd")).toBeNull()
      expect(toSafeHttpUrl("/relative/path")).toBeNull()
      expect(toSafeHttpUrl("")).toBeNull()
      expect(toSafeHttpUrl(null)).toBeNull()
      expect(toSafeHttpUrl(undefined)).toBeNull()
    })
  })

  describe("XSS prevention in CitationPanel, SourceViewerPage, and mapBackendCitations", () => {
    it("blocks javascript: and data: links in CitationPanel and hardens safe https links", () => {
      const citations: Citation[] = [
        {
          refId: 1,
          documentId: null,
          documentName: "Malicious JS Source",
          pageNumber: null,
          chunkIndex: null,
          snippet: "XSS payload attempt",
          sourceKind: "web",
          url: "javascript:alert(1)",
        },
        {
          refId: 2,
          documentId: null,
          documentName: "Malicious Data Source",
          pageNumber: null,
          chunkIndex: null,
          snippet: "Data URI attempt",
          sourceKind: "web",
          url: "data:text/html,<script>alert(1)</script>",
        },
        {
          refId: 3,
          documentId: null,
          documentName: "Safe Web Source",
          pageNumber: null,
          chunkIndex: null,
          snippet: "Legitimate web evidence",
          sourceKind: "web",
          url: "https://docs.example.org/rag",
        },
      ]

      const { container } = render(
        <MemoryRouter>
          <CitationPanel citations={citations} workspaceDocuments={[]} onClose={vi.fn()} />
        </MemoryRouter>,
      )

      const links = container.querySelectorAll("a")
      expect(links).toHaveLength(1)
      expect(links[0]).toHaveAttribute("href", "https://docs.example.org/rag")
      expect(links[0]).toHaveAttribute("target", "_blank")
      expect(links[0]).toHaveAttribute("rel", "noopener noreferrer")
    })

    it("blocks malicious web citation URL in SourceViewerPage and renders safe URL with noopener noreferrer", async () => {
      vi.stubGlobal(
        "fetch",
        vi.fn().mockImplementation(() => Promise.resolve(new Response("Not found", { status: 404 }))),
      )
      useAppStore.setState({
        conversations: [
          {
            id: "conv_web",
            workspaceId: "ws_1",
            title: "Web Citations",
            createdAt: "2026-12-26T00:00:00Z",
            updatedAt: "2026-12-26T00:00:00Z",
            messages: [
              {
                id: "m1",
                role: "assistant",
                content: "Answer [1] [2]",
                createdAt: "2026-12-26T00:00:00Z",
                citations: [
                  {
                    refId: 1,
                    documentId: null,
                    sourceId: "web_evil",
                    documentName: "Evil Site",
                    pageNumber: null,
                    chunkIndex: null,
                    snippet: "Evil snippet",
                    sourceKind: "web",
                    url: "javascript:alert('xss')",
                  },
                  {
                    refId: 2,
                    documentId: null,
                    sourceId: "web_safe",
                    documentName: "Good Site",
                    pageNumber: null,
                    chunkIndex: null,
                    snippet: "Good snippet",
                    sourceKind: "web",
                    url: "https://example.org/article",
                  },
                ],
              },
            ],
          },
        ],
      })

      const maliciousView = render(
        <MemoryRouter initialEntries={["/documents/web_evil?fromChat=conv_web&cite=1"]}>
          <Routes>
            <Route path="/documents/:documentId" element={<SourceViewerPage />} />
          </Routes>
        </MemoryRouter>,
      )
      expect(await screen.findByText("Evil Site")).toBeInTheDocument()
      expect(maliciousView.container.querySelector("a")).toBeNull()
      maliciousView.unmount()

      const safeView = render(
        <MemoryRouter initialEntries={["/documents/web_safe?fromChat=conv_web&cite=2"]}>
          <Routes>
            <Route path="/documents/:documentId" element={<SourceViewerPage />} />
          </Routes>
        </MemoryRouter>,
      )
      expect(await screen.findByText("Good Site")).toBeInTheDocument()
      const safeLink = safeView.container.querySelector("a")
      expect(safeLink).not.toBeNull()
      expect(safeLink).toHaveAttribute("href", "https://example.org/article")
      expect(safeLink).toHaveAttribute("rel", "noopener noreferrer")
    })

    it("strips unsafe URLs when mapping backend citations", () => {
      const mapped = mapBackendCitations([
        {
          ref_id: 1,
          document_id: null,
          document_name: "Evil",
          snippet: "bad",
          url: "javascript:alert(1)",
        } as never,
        {
          ref_id: 2,
          document_id: null,
          document_name: "Good",
          snippet: "ok",
          url: "https://example.com/page",
        } as never,
      ])

      expect(mapped[0].url).toBeUndefined()
      expect(mapped[1].url).toBe("https://example.com/page")
    })
  })

  describe("Logout, OAuth hash switch, and cross-account isolation", () => {
    it("clears token, user, persisted knowledge-ai-store, and Zustand in-memory state on logout()", async () => {
      seedPrivateSessionForUserA()
      expect(localStorage.getItem(STORE_STORAGE_KEY)).not.toBeNull()

      const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }))
      vi.stubGlobal("fetch", fetchMock)

      const ok = await logout()
      expect(ok).toBe(true)
      expectSessionCompletelyCleared()
    })

    it("wipes stale user profile and persisted store before saving new OAuth token from hash", () => {
      seedPrivateSessionForUserA()
      window.history.replaceState(null, "", "/login#access_token=oauth_token_user_b")

      const consumed = consumeOAuthTokenFromHash()
      expect(consumed).toBe(true)
      expect(getAuthToken()).toBe("oauth_token_user_b")
      expect(getStoredUser()).toBeNull()
      expect(localStorage.getItem("pbl6_auth_user")).toBeNull()
      expect(localStorage.getItem(STORE_STORAGE_KEY)).toBeNull()
      expect(useAppStore.getState().workspaces).toEqual([])
      expect(useAppStore.getState().conversations).toEqual([])
      expect(window.location.hash).toBe("")
    })

    it("clears previous user store when storeSession switches to a different user id", () => {
      seedPrivateSessionForUserA()

      storeSession({
        access_token: "token_user_b",
        token_type: "bearer",
        workspace_id: "ws_user_b",
        user: {
          id: "user_b",
          email: "b@example.com",
          name: "User B",
        },
      })

      expect(getStoredUser()?.id).toBe("user_b")
      expect(useAppStore.getState().workspaces).toEqual([])
      expect(useAppStore.getState().conversations).toEqual([])
    })
  })

  describe("Consistent HTTP 401 session cleanup across auth, chat, and XHR upload", () => {
    it("clears session when updateProfile receives 401", async () => {
      seedPrivateSessionForUserA()
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 })),
      )

      await expect(updateProfile({ name: "Hacker" })).rejects.toThrow()
      expectSessionCompletelyCleared()
    })

    it("clears session when changePassword receives 401", async () => {
      seedPrivateSessionForUserA()
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 })),
      )

      await expect(changePassword("old", "newPass123")).rejects.toThrow()
      expectSessionCompletelyCleared()
    })

    it("clears session immediately on 401 from /api/v1/chat/stream without falling back to /chat/query", async () => {
      seedPrivateSessionForUserA()
      const fetchMock = vi
        .fn()
        .mockResolvedValue(new Response(JSON.stringify({ detail: "Expired" }), { status: 401 }))
      vi.stubGlobal("fetch", fetchMock)

      await expect(
        sendChatMessageService({
          conversationId: "conv_a",
          workspaceId: "ws_private_a",
          query: "Hello",
          mode: "local",
          modelId: "auto",
          backendOnline: true,
        }),
      ).rejects.toThrow(/hết hạn/i)

      expect(fetchMock).toHaveBeenCalledTimes(1)
      expectSessionCompletelyCleared()
    })

    it("clears session on 401 from /api/v1/chat/query fallback", async () => {
      seedPrivateSessionForUserA()
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(new Response("Not Found", { status: 404 }))
        .mockResolvedValueOnce(new Response("Unauthorized", { status: 401 }))
      vi.stubGlobal("fetch", fetchMock)

      await expect(
        sendChatMessageService({
          conversationId: "conv_a",
          workspaceId: "ws_private_a",
          query: "Hello",
          mode: "local",
          modelId: "auto",
          backendOnline: true,
        }),
      ).rejects.toThrow(/hết hạn/i)

      expect(fetchMock).toHaveBeenCalledTimes(2)
      expectSessionCompletelyCleared()
    })

    it("clears session when uploadDocumentWithProgress XHR receives 401", async () => {
      seedPrivateSessionForUserA()

      class MockUnauthorizedXHR {
        status = 401
        responseText = "Unauthorized"
        upload = { onprogress: null as ((ev: ProgressEvent) => void) | null }
        onload: (() => void) | null = null
        onerror: (() => void) | null = null
        open() {}
        setRequestHeader() {}
        abort() {}
        send() {
          this.onload?.()
        }
      }

      vi.stubGlobal("XMLHttpRequest", MockUnauthorizedXHR)

      const file = new File(["hello"], "secret.txt", { type: "text/plain" })
      await expect(uploadDocumentWithProgress("ws_private_a", file)).rejects.toThrow("Unauthorized")
      expectSessionCompletelyCleared()
    })
  })
})
