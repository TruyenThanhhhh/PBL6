import { ArrowUpRight, FileText, GitCompare, GraduationCap } from "lucide-react"
import { ExportFormatMenu } from "@/components/common/ExportFormatMenu"
import { Button } from "@/components/ui"
import type { ChatActionArtifact } from "@/types"

export function ChatMessageActionCards({
  artifact,
  fallbackMarkdown,
  onOpenStudyTab,
  onSaveComposedNote,
}: {
  artifact: ChatActionArtifact
  fallbackMarkdown: string
  onOpenStudyTab: (studyTab: string) => void
  onSaveComposedNote: (title: string, content: string) => void
}) {
  return (
    <>
      {["create_quiz", "create_flashcards", "create_mindmap", "create_plan"].includes(
        artifact.action_type,
      ) ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#087F73]/30 bg-[#F1F6F5] px-3.5 py-2.5">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-[#087F73]">
              <GraduationCap className="h-4 w-4 shrink-0" />
              <span className="truncate">{artifact.title || "Học liệu AI"}</span>
            </div>
            {artifact.summary ? (
              <div className="mt-0.5 text-[11px] text-[#647C79]">{artifact.summary}</div>
            ) : null}
          </div>
          <Button
            size="sm"
            leftIcon={<ArrowUpRight className="h-3.5 w-3.5" />}
            onClick={() => onOpenStudyTab(artifact.study_tab ?? "quiz")}
          >
            Mở Học liệu ngay
          </Button>
        </div>
      ) : null}

      {artifact.action_type === "compose_document" && artifact.markdown ? (
        <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-[#087F73]/30 bg-[#F1F6F5] px-3.5 py-2.5">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-[#172B29]">
              <FileText className="h-4 w-4 shrink-0 text-[#087F73]" />
              <span className="truncate">{artifact.title || "Văn bản đã soạn thảo"}</span>
            </div>
            <div className="mt-0.5 text-[11px] text-[#647C79]">
              {artifact.summary || "Xuất trực tiếp ra Word (.docx), PDF hoặc Markdown."}
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() =>
                onSaveComposedNote(
                  artifact.title || "Văn bản từ Chat AI",
                  artifact.markdown || fallbackMarkdown,
                )
              }
            >
              Lưu vào Ghi chú
            </Button>
            <ExportFormatMenu
              title={artifact.title || "Van_ban_AI"}
              content={artifact.markdown}
              label="Xuất tệp"
              size="sm"
              variant="default"
            />
          </div>
        </div>
      ) : null}

      {artifact.action_type === "version_diff" && artifact.markdown ? (
        <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-[#DCE7E4] bg-[#F1F6F5] px-3.5 py-2.5">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-[#172B29]">
              <GitCompare className="h-4 w-4 shrink-0 text-[#087F73]" />
              <span className="truncate">{artifact.title}</span>
            </div>
            <div className="mt-0.5 text-[11px] text-[#647C79]">
              Tương đồng: {artifact.similarity_percent ?? 100}% · Phát hiện{" "}
              {artifact.total_changes ?? 0} điểm khác biệt
            </div>
          </div>
          <ExportFormatMenu
            title={artifact.title || "Doi_chieu_phien_ban"}
            content={artifact.markdown}
            label="Xuất báo cáo đối chiếu"
            size="sm"
          />
        </div>
      ) : null}
    </>
  )
}
