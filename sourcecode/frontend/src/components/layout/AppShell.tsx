import { Suspense, useEffect } from "react"
import { Outlet } from "react-router-dom"
import { AppSidebar } from "./Sidebar"
import { AppHeader } from "./Header"
import { ConnectionBanner } from "@/components/common/ConnectionBanner"
import { GlobalSearch } from "@/features/search/GlobalSearch"
import { useAppStore } from "@/store/app-store"
import { useSystemStatus } from "@/hooks/useSystemStatus"

function OutletLoadingFallback() {
  return (
    <div className="flex min-h-[40vh] items-center justify-center p-6">
      <div className="flex items-center gap-2.5 text-sm text-[#647C79]">
        <span className="h-4 w-4 animate-spin rounded-full border-2 border-[#087F73] border-t-transparent" />
        <span>Đang tải giao diện...</span>
      </div>
    </div>
  )
}

export function AppShell() {
  const theme = useAppStore((s) => s.theme)
  useSystemStatus()

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark")
  }, [theme])

  return (
    <div className="flex h-screen w-full flex-col overflow-hidden bg-white text-[#172B29]">
      <AppHeader />
      <ConnectionBanner />
      <div className="flex min-h-0 flex-1 overflow-hidden">
        <AppSidebar />
        <main id="main-content" className="min-h-0 min-w-0 flex-1 overflow-y-auto bg-white">
          <Suspense fallback={<OutletLoadingFallback />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
      <GlobalSearch />
    </div>
  )
}
