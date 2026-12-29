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
      <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-xl bg-brand text-white shadow-2xs">
        <Sparkles className="h-4.5 w-4.5" />
      </div>

      <h2 className="text-xl font-bold tracking-tight text-ink sm:text-2xl">
        Bạn muốn tìm hiểu điều gì?
      </h2>

      <div className="mt-6 grid w-full max-w-xl grid-cols-1 gap-2.5 sm:grid-cols-2 text-left">
        {suggestionCards.map((item) => (
          <button
            key={item.title}
            type="button"
            onClick={() => onSelectPrompt(item.prompt)}
            className="group flex items-center justify-between gap-2.5 rounded-xl border border-line bg-bg-secondary/70 px-3.5 py-3 shadow-2xs transition-all hover:border-brand hover:bg-bg"
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="flex h-6.5 w-6.5 shrink-0 items-center justify-center rounded-lg border border-line bg-bg text-brand group-hover:border-brand/60">
                <item.icon className="h-3.5 w-3.5" />
              </div>
              <span className="truncate text-xs font-semibold text-ink group-hover:text-brand">
                {item.title}
              </span>
            </div>
            <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-muted transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-brand" />
          </button>
        ))}
      </div>
    </div>
  )
}
