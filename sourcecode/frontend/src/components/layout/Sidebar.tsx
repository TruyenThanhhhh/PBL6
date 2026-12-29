import { useEffect, useMemo, useState } from "react"
import { useLocation, useNavigate } from "react-router-dom"
import {
  FileText,
  GraduationCap,
  MessageSquare,
  MoreHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Settings,
  Trash2,
  X,
} from "lucide-react"
import {
  createConversationApi,
  deleteConversationApi,
  renameConversationApi,
} from "@/services/api"
import { getAuthToken } from "@/services/auth-service"
import { ConfirmDialog, NameDialog } from "@/components/common/NameDialog"
import { ICON_TILE_THEMES } from "@/components/common/pebble-themes"
import {
  Button,
  DropdownMenu,
  DropdownMenuItem,
  DropdownMenuSeparator,
  Tooltip,
} from "@/components/ui"
import { useAppStore } from "@/store/app-store"
import type { Conversation } from "@/types"
import { cn } from "@/utils/cn"

export function AppSidebar() {
  const collapsed = useAppStore((s) => s.sidebarCollapsed)
  const toggle = useAppStore((s) => s.toggleSidebar)
  const mobile = useAppStore((s) => s.mobileNavOpen)
  const setMobile = useAppStore((s) => s.setMobileNavOpen)

  const workspaces = useAppStore((s) => s.workspaces)
  const conversations = useAppStore((s) => s.conversations)
  const current = useAppStore((s) => s.currentWorkspaceId)

  const createConversation = useAppStore((s) => s.createConversation)
  const renameConversation = useAppStore((s) => s.renameConversation)
  const deleteConversation = useAppStore((s) => s.deleteConversation)
  const toast = useAppStore((s) => s.toast)

  const navigate = useNavigate()
  const location = useLocation()

  const [renameTarget, setRenameTarget] = useState<Conversation | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Conversation | null>(null)

  useEffect(() => {
    if (!mobile) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobile(false)
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [mobile, setMobile])

  const currentWs = workspaces.find((w) => w.id === current) ?? workspaces[0]
  const currentWsId = currentWs?.id ?? "ws_default"

  const wsConversations = useMemo(
    () => conversations.filter((c) => c.workspaceId === currentWsId),
    [conversations, currentWsId],
  )

  const handleNewChat = async () => {
    if (getAuthToken()) {
      try {
        const created = await createConversationApi(currentWsId, "Cuộc trò chuyện mới")
        useAppStore.setState((s) => ({
          conversations: [created, ...s.conversations],
        }))
        navigate(`/chat/${created.id}`)
        setMobile(false)
        return
      } catch (err) {
        console.error("Create conversation API error in sidebar:", err)
      }
    }
    const conv = createConversation(currentWsId, "Cuộc trò chuyện mới")
    navigate(`/chat/${conv.id}`)
    setMobile(false)
  }

  const isDocsRoute =
    location.pathname === "/documents" || location.pathname.startsWith("/documents/")
  const isStudyRoute = location.pathname === "/study"
  const isChatRoute =
    !isDocsRoute &&
    !isStudyRoute &&
    (location.pathname === "/chat" ||
      location.pathname.startsWith("/chat/") ||
      location.pathname === "/studio" ||
      location.pathname === "/dashboard")

  const activeNavId: "chat" | "documents" | "study" = isDocsRoute
    ? "documents"
    : isStudyRoute
      ? "study"
      : "chat"

  const navItems = [
    {
      id: "chat" as const,
      label: "Chat AI",
      icon: MessageSquare,
      tile: ICON_TILE_THEMES[0], // Terracotta
      onClick: () => {
        navigate("/chat")
        setMobile(false)
      },
    },
    {
      id: "documents" as const,
      label: "Tài liệu",
      icon: FileText,
      tile: ICON_TILE_THEMES[3], // Sky
      onClick: () => {
        navigate("/documents")
        setMobile(false)
      },
    },
    {
      id: "study" as const,
      label: "Học liệu",
      icon: GraduationCap,
      tile: ICON_TILE_THEMES[1], // Amber
      onClick: () => {
        navigate("/study")
        setMobile(false)
      },
    },
  ]

  const activeConvId = useMemo(() => {
    const parts = location.pathname.split("/").filter(Boolean)
    if (parts[0] === "chat" && parts[1]) return parts[1]
    return wsConversations[0]?.id ?? null
  }, [location.pathname, wsConversations])

  const settingsActive = location.pathname.startsWith("/settings")

  return (
    <>
      {mobile ? (
        <button
          type="button"
          className="fixed inset-0 z-30 bg-[#231F1D]/30 backdrop-blur-[2px] md:hidden"
          aria-label="Đóng menu điều hướng"
          onClick={() => setMobile(false)}
        />
      ) : null}

      <aside
        aria-label="Thanh điều hướng Workspace Studio"
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex h-full shrink-0 flex-col border-r border-[#EAE2D9] bg-[#F5F0EA] text-[13px] transition-[width,transform] duration-200 md:static md:z-auto md:translate-x-0",
          collapsed
            ? "w-[232px] md:w-[60px]"
            : "w-[232px] md:w-[17%] md:min-w-[216px] md:max-w-[260px]",
          mobile ? "translate-x-0" : "-translate-x-full md:translate-x-0",
        )}
      >
        {/* Top New Chat CTA (Espresso Pill) + Collapse Button */}
        <div
          className={cn(
            "flex items-center justify-between gap-1.5 px-3 pt-3 pb-2.5",
            collapsed && "md:flex-col md:justify-center md:px-2",
          )}
        >
          {collapsed ? (
            <Tooltip content="Mở rộng thanh bên" side="right">
              <button
                type="button"
                onClick={toggle}
                className="hidden h-8 w-8 cursor-pointer items-center justify-center rounded-xl text-[#786F68] transition-colors hover:bg-white hover:text-[#231F1D] md:flex"
                aria-label="Mở rộng Sidebar"
              >
                <PanelLeftOpen className="h-4 w-4" />
              </button>
            </Tooltip>
          ) : null}

          <Tooltip content="Bắt đầu hội thoại mới" side={collapsed ? "right" : "bottom"}>
            <button
              type="button"
              onClick={handleNewChat}
              className={cn(
                "group inline-flex cursor-pointer items-center justify-center gap-1.5 rounded-full bg-[#231F1D] text-xs font-semibold text-[#FAF8F5] shadow-[0_4px_12px_-4px_rgba(35,31,29,0.35)] transition-all duration-200 hover:bg-[#C8754B]",
                collapsed ? "h-9 w-9 md:px-0" : "h-9 flex-1 px-3.5",
              )}
              aria-label="Hội thoại mới"
            >
              <Plus className="h-3.5 w-3.5 shrink-0 transition-transform duration-200 group-hover:rotate-90" />
              <span className={cn("truncate", collapsed && "md:hidden")}>Hội thoại mới</span>
            </button>
          </Tooltip>

          {!collapsed ? (
            <Tooltip content="Thu gọn thanh bên" side="bottom">
              <button
                type="button"
                className="hidden h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-xl text-[#786F68] transition-colors hover:bg-white/80 hover:text-[#231F1D] md:inline-flex"
                onClick={toggle}
                aria-label="Thu gọn Sidebar"
              >
                <PanelLeftClose className="h-4 w-4" />
              </button>
            </Tooltip>
          ) : null}

          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7 shrink-0 text-[#786F68] md:hidden"
            onClick={() => setMobile(false)}
            aria-label="Đóng menu"
          >
            <X className="h-4 w-4" />
          </Button>
        </div>

        {/* 1. Main Navigation with Colorful Animated Icon Tiles */}
        <nav className="flex shrink-0 flex-col gap-1 px-2.5 py-1.5" aria-label="Chức năng Studio">
          {navItems.map((item) => {
            const active = activeNavId === item.id
            const btn = (
              <button
                key={item.id}
                type="button"
                onClick={item.onClick}
                className={cn(
                  "group flex w-full cursor-pointer items-center gap-2.5 rounded-xl px-2 py-1.5 text-left text-[13px] transition-all duration-200",
                  active
                    ? "border border-[#E7DDD1] bg-white font-semibold text-[#231F1D] shadow-[0_2px_8px_rgba(35,31,29,0.05)]"
                    : "border border-transparent font-medium text-[#6E655F] hover:bg-white/65 hover:text-[#231F1D]",
                  collapsed && "md:justify-center md:px-1",
                )}
              >
                <span
                  className={cn(
                    "pebble-icon-tile flex h-6.5 w-6.5 shrink-0 items-center justify-center rounded-lg ring-1",
                    active
                      ? cn(item.tile.bg, item.tile.text, item.tile.ring)
                      : "bg-white/75 text-[#786F68] ring-[#E6DDD2] group-hover:bg-white group-hover:text-[#231F1D]",
                  )}
                >
                  <item.icon className="h-3.5 w-3.5" />
                </span>
                <span className={cn("flex-1 truncate", collapsed && "md:hidden")}>
                  {item.label}
                </span>
              </button>
            )

            return collapsed ? (
              <Tooltip key={item.id} content={item.label} side="right">
                {btn}
              </Tooltip>
            ) : (
              btn
            )
          })}
        </nav>

        {/* 2. Conversation History */}
        <div
          className={cn(
            "mt-1 flex-1 space-y-4 overflow-y-auto border-t border-[#EAE2D9] px-2.5 py-3",
            collapsed && "md:hidden",
          )}
        >
          <div>
            <div className="mb-1.5 flex items-center justify-between px-1.5">
              <span className="text-[11px] font-semibold tracking-wider text-[#8D837B] uppercase">
                Lịch sử
              </span>
              <button
                type="button"
                onClick={handleNewChat}
                className="cursor-pointer rounded-md p-0.5 text-[#786F68] transition-colors hover:bg-white hover:text-[#C8754B]"
                title="Hội thoại mới"
                aria-label="Hội thoại mới"
              >
                <Plus className="h-3.5 w-3.5" />
              </button>
            </div>

            {wsConversations.length === 0 ? (
              <p className="px-1.5 text-xs text-[#8D837B]">Chưa có hội thoại</p>
            ) : (
              <ul className="space-y-0.5">
                {wsConversations.map((c) => {
                  const active = isChatRoute && c.id === activeConvId
                  return (
                    <li
                      key={c.id}
                      className={cn(
                        "group flex items-center justify-between gap-1 rounded-xl px-2 py-1.5 text-xs transition-colors",
                        active
                          ? "border border-[#E7DDD1] bg-white font-semibold text-[#B4623B] shadow-[0_1px_4px_rgba(35,31,29,0.04)]"
                          : "text-[#6E655F] hover:bg-white/60 hover:text-[#231F1D]",
                      )}
                    >
                      <button
                        type="button"
                        onClick={() => {
                          navigate(`/chat/${c.id}`)
                          setMobile(false)
                        }}
                        className="min-w-0 flex-1 cursor-pointer truncate text-left text-xs"
                      >
                        {c.title}
                      </button>

                      <DropdownMenu
                        align="end"
                        trigger={
                          <button
                            type="button"
                            aria-label={`Tùy chọn cho ${c.title}`}
                            className="cursor-pointer rounded-md p-0.5 text-[#8D837B] opacity-0 transition-opacity hover:text-[#231F1D] group-hover:opacity-100 focus:opacity-100"
                          >
                            <MoreHorizontal className="h-3.5 w-3.5" />
                          </button>
                        }
                      >
                        <DropdownMenuItem
                          icon={<Pencil className="h-3.5 w-3.5" />}
                          onClick={() => setRenameTarget(c)}
                        >
                          Đổi tên
                        </DropdownMenuItem>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem
                          tone="danger"
                          icon={<Trash2 className="h-3.5 w-3.5" />}
                          onClick={() => setDeleteTarget(c)}
                        >
                          Xóa
                        </DropdownMenuItem>
                      </DropdownMenu>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </div>

        {/* Footer Sidebar: Settings */}
        <div className="shrink-0 border-t border-[#EAE2D9] p-2.5">
          {collapsed ? (
            <Tooltip content="Cài đặt hệ thống" side="right">
              <button
                type="button"
                onClick={() => {
                  navigate("/settings")
                  setMobile(false)
                }}
                className={cn(
                  "flex h-9 w-9 cursor-pointer items-center justify-center rounded-xl text-[#786F68] transition-colors hover:bg-white hover:text-[#231F1D]",
                  settingsActive &&
                    "border border-[#E7DDD1] bg-white font-semibold text-[#2A7A53] shadow-2xs",
                )}
                aria-label="Cài đặt"
              >
                <Settings className="h-4 w-4" />
              </button>
            </Tooltip>
          ) : (
            <button
              type="button"
              onClick={() => {
                navigate("/settings")
                setMobile(false)
              }}
              className={cn(
                "group flex w-full cursor-pointer items-center gap-2.5 rounded-xl px-2 py-1.5 text-left text-[13px] transition-colors",
                settingsActive
                  ? "border border-[#E7DDD1] bg-white font-semibold text-[#231F1D] shadow-[0_2px_8px_rgba(35,31,29,0.04)]"
                  : "font-medium text-[#6E655F] hover:bg-white/65 hover:text-[#231F1D]",
              )}
              aria-label="Cài đặt"
            >
              <span
                className={cn(
                  "pebble-icon-tile flex h-6.5 w-6.5 shrink-0 items-center justify-center rounded-lg ring-1",
                  settingsActive
                    ? cn(ICON_TILE_THEMES[2].bg, ICON_TILE_THEMES[2].text, ICON_TILE_THEMES[2].ring)
                    : "bg-white/75 text-[#786F68] ring-[#E6DDD2] group-hover:bg-white group-hover:text-[#231F1D]",
                )}
              >
                <Settings className="h-3.5 w-3.5" />
              </span>
              <span className="flex-1 truncate">Cài đặt</span>
            </button>
          )}
        </div>
      </aside>

      <NameDialog
        open={Boolean(renameTarget)}
        title="Đổi tên cuộc trò chuyện"
        initialName={renameTarget?.title ?? ""}
        onClose={() => setRenameTarget(null)}
        onSubmit={(name) => {
          if (renameTarget) {
            renameConversation(renameTarget.id, name)
            if (getAuthToken()) {
              renameConversationApi(renameTarget.id, name).catch(() => {})
            }
            toast({ title: "Đã đổi tên hội thoại", description: name, tone: "success" })
            setRenameTarget(null)
          }
        }}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Xóa cuộc trò chuyện?"
        description={
          deleteTarget
            ? `Bạn có chắc muốn xóa cuộc trò chuyện "${deleteTarget.title}"?`
            : undefined
        }
        onClose={() => setDeleteTarget(null)}
        onConfirm={async () => {
          if (!deleteTarget) return
          const targetId = deleteTarget.id
          if (getAuthToken()) {
            try {
              await deleteConversationApi(targetId)
            } catch (err) {
              console.error("Delete conversation API error in sidebar:", err)
            }
          }
          deleteConversation(targetId)
          setDeleteTarget(null)
          toast({ title: "Đã xóa cuộc trò chuyện", tone: "info" })
          if (activeConvId === targetId) {
            const remaining = wsConversations.filter((c) => c.id !== targetId)
            navigate(remaining[0] ? `/chat/${remaining[0].id}` : "/chat")
          }
        }}
      />
    </>
  )
}
