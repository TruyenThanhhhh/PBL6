import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { streamAiSummaryApi } from "@/services/api/study"
import { sendChatMessageService } from "@/services/chat-service"

function createChunkedStream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder()
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk))
      }
      controller.close()
    },
  })
}

describe("Issue #66: SSE parser correctness, no 4xx/5xx double-submit, real error messages & trailing buffer flush", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("ignores SSE protocol lines (: heartbeat, event:, id:, retry:) and malformed lines without polluting AI answer", async () => {
    const stream = createChunkedStream([
      ": heartbeat\n",
      "event: message\n",
      "id: evt-1\n",
      "retry: 3000\n",
      'data: {"delta": "Xin chào "}\n\n',
      ": keep-alive\n",
      "data: {not-valid-json\n",
      'data: {"delta": "thế giới!"}\n',
      "data: [DONE]",
    ])
    const releaseLockSpy = vi.fn()
    const origGetReader = stream.getReader.bind(stream)
    vi.spyOn(stream, "getReader").mockImplementation(() => {
      const reader = origGetReader()
      const origRelease = reader.releaseLock.bind(reader)
      reader.releaseLock = () => {
        releaseLockSpy()
        origRelease()
      }
      return reader
    })

    const fetchMock = vi.fn().mockResolvedValue(
      new Response(stream, {
        status: 200,
        headers: { "Content-Type": "text/event-stream; charset=utf-8" },
      }),
    )
    vi.stubGlobal("fetch", fetchMock)

    const res = await sendChatMessageService({
      conversationId: "conv_1",
      workspaceId: "ws_1",
      query: "Hello",
      mode: "local",
      modelId: "gemma3:4b",
      backendOnline: true,
    })

    expect(res.message.content).toBe("Xin chào thế giới!")
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(releaseLockSpy).toHaveBeenCalledTimes(1)
  })

  it("does NOT double-submit to /chat/query on HTTP 422/500/429 and surfaces the real backend error detail", async () => {
    for (const [status, detail] of [
      [422, "Câu hỏi quá dài vượt quá 12000 ký tự"],
      [500, "Ollama timeout sau 120s"],
      [429, "Quá nhiều yêu cầu, thử lại sau 30 giây"],
    ] as const) {
      const fetchMock = vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail }), {
          status,
          headers: { "Content-Type": "application/json" },
        }),
      )
      vi.stubGlobal("fetch", fetchMock)

      await expect(
        sendChatMessageService({
          conversationId: "conv_1",
          workspaceId: "ws_1",
          query: "Test error",
          mode: "local",
          modelId: "gemma3:4b",
          backendOnline: true,
        }),
      ).rejects.toThrow(detail)

      // Tuyệt đối chỉ gọi /api/v1/chat/stream đúng 1 lần, không fallback sang /chat/query
      expect(fetchMock).toHaveBeenCalledTimes(1)
    }
  })

  it("falls back to /api/v1/chat/query ONLY when /api/v1/chat/stream returns 404 or 405", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response("Not Found", { status: 404 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            answer: "Trả lời từ /chat/query fallback",
            citations: [],
            engine: "backend_rag",
            model_used: "gemma3:4b",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
    vi.stubGlobal("fetch", fetchMock)

    const res = await sendChatMessageService({
      conversationId: "conv_1",
      workspaceId: "ws_1",
      query: "Fallback test",
      mode: "local",
      modelId: "gemma3:4b",
      backendOnline: true,
    })

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(res.message.content).toBe("Trả lời từ /chat/query fallback")
  })

  it("reports offline connection error only when fetch throws a genuine network TypeError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")))

    await expect(
      sendChatMessageService({
        conversationId: "conv_1",
        workspaceId: "ws_1",
        query: "Offline test",
        mode: "local",
        modelId: "gemma3:4b",
        backendOnline: true,
      }),
    ).rejects.toThrow(/Không thể kết nối đến máy chủ AI/i)
  })

  it("flushes trailing buffer without newline in streamAiSummaryApi so final done/error event is never dropped", async () => {
    const doneStream = createChunkedStream([
      ": heartbeat\n",
      'data: {"type": "token", "title": "Tóm tắt Chương 1", "content": "Phần 1. "}\n',
      // Event cuối cùng KHÔNG có ký tự '\n' ở cuối
      'data: {"type": "done", "title": "Tóm tắt Chương 1", "markdown": "Phần 1. Kết luận cuối cùng."}',
    ])
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(doneStream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        }),
      ),
    )

    const res = await streamAiSummaryApi({ workspace_id: "ws_1" })
    expect(res.title).toBe("Tóm tắt Chương 1")
    expect(res.markdown).toBe("Phần 1. Kết luận cuối cùng.")
    expect(res.error).toBeUndefined()

    // Kiểm tra thêm trường hợp event `error` cuối cùng không có '\n'
    const errStream = createChunkedStream([
      'data: {"type": "error", "error": "Không tìm thấy đoạn văn bản để tóm tắt"}',
    ])
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(errStream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        }),
      ),
    )
    const errRes = await streamAiSummaryApi({ workspace_id: "ws_1" })
    expect(errRes.error).toBe("Không tìm thấy đoạn văn bản để tóm tắt")
    expect(errRes.is_mock).toBe(true)
  })
})
