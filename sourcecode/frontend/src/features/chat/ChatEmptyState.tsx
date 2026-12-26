import { ArrowUpRight, Sparkles } from "lucide-react"
import type { ChatSuggestionCard } from "./chat-utils"

export function ChatEmptyState({
  suggestionCards,
  onSelectPrompt,
}: {
  suggestionCards: ChatSuggestionCard[]
  onSelectPrompt: (prompt: string) => void
}) {
  return (
    <div className="my-auto flex flex-col items-center justify-center py-6 text-center">
      <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-xl bg-[#087F73] text-white shadow-2xs">
        <Sparkles className="h-4.5 w-4.5" />
      </div>

      <h2 className="text-xl font-bold tracking-tight text-[#172B29] sm:text-2xl">
        Bạn muốn tìm hiểu điều gì?
      </h2>

      <div className="mt-6 grid w-full max-w-xl grid-cols-1 gap-2.5 sm:grid-cols-2 text-left">
        {suggestionCards.map((item) => (
          <button
            key={item.title}
            type="button"
            onClick={() => onSelectPrompt(item.prompt)}
            className="group flex items-center justify-between gap-2.5 rounded-xl border border-[#DCE7E4] bg-[#F1F6F5] px-3.5 py-3 transition-all hover:border-[#087F73] hover:bg-white shadow-2xs"
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="flex h-6.5 w-6.5 shrink-0 items-center justify-center rounded-lg bg-white text-[#087F73] border border-[#DCE7E4] group-hover:border-[#087F73]">
                <item.icon className="h-3.5 w-3.5" />
              </div>
              <span className="text-xs font-semibold text-[#172B29] group-hover:text-[#087F73] truncate">
                {item.title}
              </span>
            </div>
            <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-[#647C79] transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-[#087F73]" />
          </button>
        ))}
      </div>
    </div>
  )
}
