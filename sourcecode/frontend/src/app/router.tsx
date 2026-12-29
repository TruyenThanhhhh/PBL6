import { Suspense, lazy } from "react"
import { Navigate, Route, Routes } from "react-router-dom"
import { AppShell } from "@/components/layout/AppShell"

const PlaceholderPage = lazy(() =>
  import("@/components/common/PlaceholderPage").then((m) => ({ default: m.PlaceholderPage })),
)
const WelcomePage = lazy(() =>
  import("@/features/welcome/WelcomePage").then((m) => ({ default: m.WelcomePage })),
)
const WorkspaceHubPage = lazy(() =>
  import("@/features/workspaces/WorkspaceHubPage").then((m) => ({ default: m.WorkspaceHubPage })),
)
const WorkspaceDetailPage = lazy(() =>
  import("@/features/workspaces/WorkspaceDetailPage").then((m) => ({
    default: m.WorkspaceDetailPage,
  })),
)
const NotebookDetailPage = lazy(() =>
  import("@/features/workspaces/NotebookDetailPage").then((m) => ({
    default: m.NotebookDetailPage,
  })),
)
const DocumentsPage = lazy(() =>
  import("@/features/documents/DocumentsPage").then((m) => ({ default: m.DocumentsPage })),
)
const ChatPage = lazy(() =>
  import("@/features/chat/ChatPage").then((m) => ({ default: m.ChatPage })),
)
const SourceViewerPage = lazy(() =>
  import("@/features/source-viewer/SourceViewerPage").then((m) => ({
    default: m.SourceViewerPage,
  })),
)
const StudyToolsPage = lazy(() =>
  import("@/features/study-tools/StudyToolsPage").then((m) => ({ default: m.StudyToolsPage })),
)
const SettingsPage = lazy(() =>
  import("@/features/settings/SettingsPage").then((m) => ({ default: m.SettingsPage })),
)
const DesignSystemPage = lazy(() =>
  import("@/features/design-system/DesignSystemPage").then((m) => ({
    default: m.DesignSystemPage,
  })),
)
const LoginPage = lazy(() =>
  import("@/features/auth/LoginPage").then((m) => ({ default: m.LoginPage })),
)
const OnboardingPage = lazy(() =>
  import("@/features/onboarding/OnboardingPage").then((m) => ({ default: m.OnboardingPage })),
)

function RouteLoadingFallback() {
  return (
    <div className="flex min-h-[40vh] items-center justify-center p-6">
      <div className="flex items-center gap-2.5 text-sm text-[#647C79]">
        <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#087F73] border-t-transparent" />
        <span>Đang tải giao diện...</span>
      </div>
    </div>
  )
}

export function AppRouter() {
  return (
    <Suspense fallback={<RouteLoadingFallback />}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/onboarding" element={<OnboardingPage />} />

        {/* Trang giới thiệu Welcome / Landing Page */}
        <Route path="/" element={<WelcomePage />} />
        <Route path="/welcome" element={<WelcomePage />} />

        {/* Workspace Hub (Dashboard) - Trang danh sách không gian làm việc */}
        <Route path="/hub" element={<WorkspaceHubPage />} />
        <Route path="/knowledge" element={<Navigate to="/hub" replace />} />

        {/* Workspace Studio - Không gian làm việc chuyên sâu khi chọn một Workspace */}
        <Route element={<AppShell />}>
          <Route path="/dashboard" element={<Navigate to="/chat" replace />} />
          <Route path="/studio" element={<ChatPage />} />
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/chat/:conversationId" element={<ChatPage />} />
          <Route path="/knowledge/:workspaceId" element={<WorkspaceDetailPage />} />
          <Route path="/knowledge/:workspaceId/notebooks/:notebookId" element={<NotebookDetailPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/documents/:documentId" element={<SourceViewerPage />} />
          <Route path="/study" element={<StudyToolsPage />} />
          <Route path="/research" element={<Navigate to="/chat" replace />} />
          <Route path="/research/:projectId" element={<Navigate to="/chat" replace />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/design-system" element={<DesignSystemPage />} />
          <Route path="/placeholder" element={<PlaceholderPage />} />
          <Route path="*" element={<PlaceholderPage />} />
        </Route>
      </Routes>
    </Suspense>
  )
}
