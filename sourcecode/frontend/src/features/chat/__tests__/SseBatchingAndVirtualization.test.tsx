import { act } from "react"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { VirtualChunkList, WindowedChunkFeed } from "@/components/common/VirtualChunkList"
import * as chatUtils from "@/features/chat/chat-utils"
import { ChatMessageItem } from "@/features/chat/ChatMessageItem"
import type { ChatMessage } from "@/types"
import { createStreamDeltaBatcher } from "@/utils/stream-batcher"

describe("Issue #51: SSE delta batching, React.memo historical messages & chunk virtualization", () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it("batches rapid SSE delta bursts into <= 2 flushes per 50ms window and delivers full final content", () => {
    const flushes: string[] = []
    const batcher = createStreamDeltaBatcher<string>((val) => flushes.push(val), 50)

    let text = ""
    for (let i = 1; i <= 50; i += 1) {
      text += `tok${i} `
      batcher.push(text)
    }

    // Trong cùng tick / < 50ms: chưa flush 50 lần
    expect(flushes.length).toBeLessThanOrEqual(1)

    // Sau 1 frame (~16ms): flush lần đầu tiên với toàn bộ 50 token đã gom
    vi.advanceTimersByTime(20)
    expect(flushes).toHaveLength(1)
    expect(flushes[0]).toBe(text)

    // Đẩy tiếp 30 token trong vòng 30ms tiếp theo -> vẫn nằm gọn trong cửa sổ 50ms
    for (let i = 51; i <= 80; i += 1) {
      text += `tok${i} `
      batcher.push(text)
    }
    vi.advanceTimersByTime(20)
    expect(flushes).toHaveLength(1)

    // Khi qua ngưỡng 50ms hoặc kết thúc stream -> flush sạch không mất token
    vi.advanceTimersByTime(60)
    batcher.flushNow()
    expect(flushes.length).toBeLessThanOrEqual(2)
    expect(flushes[flushes.length - 1]).toBe(text)
  })

  it("produces 0 re-renders on completed historical ChatMessageItem instances while the last message streams", () => {
    vi.useRealTimers()

    const parseSpy = vi.spyOn(chatUtils, "parseMessageSuggestions")
    const noop = vi.fn()
    const docs: never[] = []
    const notebooks: never[] = []

    const historicalMessages: ChatMessage[] = Array.from({ length: 12 }, (_, idx) => ({
      id: `hist-${idx}`,
      role: idx % 2 === 0 ? "user" : "assistant",
      content: `Nội dung lịch sử số ${idx}`,
      createdAt: "2026-12-26T00:00:00Z",
      citations: [],
      streaming: false,
    }))

    function ChatHarness({ streamingContent }: { streamingContent: string }) {
      const streamingMsg: ChatMessage = {
        id: "stream-live",
        role: "assistant",
        content: streamingContent,
        createdAt: "2026-12-26T00:01:00Z",
        citations: [],
        streaming: true,
      }
      const all = [...historicalMessages, streamingMsg]
      return (
        <MemoryRouter>
          <div>
            {all.map((m) => (
              <ChatMessageItem
                key={m.id}
                message={m}
                documents={docs}
                notebooks={notebooks}
                busy={true}
                isCopied={false}
                isPinned={false}
                vote={undefined}
                onSelectCitation={noop}
                onRetry={noop}
                onAskSuggestion={noop}
                onPinToNote={noop}
                onCopy={noop}
                onFeedback={noop}
                onCreateStudy={noop}
                onOpenStudyTab={noop}
                onSaveComposedNote={noop}
              />
            ))}
          </div>
        </MemoryRouter>
      )
    }

    const { rerender } = render(<ChatHarness streamingContent="Xin" />)
    parseSpy.mockClear()

    // Giả lập 15 lần flush SSE liên tiếp vào tin nhắn cuối
    for (let step = 1; step <= 15; step += 1) {
      act(() => {
        rerender(<ChatHarness streamingContent={`Xin chào bước ${step}`} />)
      })
    }

    // Chỉ tin nhắn đang stream gọi lại body render (15 lần); toàn bộ tin nhắn lịch sử có CHÍNH XÁC 0 lượt re-render
    expect(parseSpy).toHaveBeenCalledTimes(15)
    const calledWithHistorical = parseSpy.mock.calls.filter(([content]) =>
      String(content).startsWith("Nội dung lịch sử"),
    )
    expect(calledWithHistorical).toHaveLength(0)
  })

  it("VirtualChunkList mounts only a small viewport slice for 180 chunks and updates window on scroll", async () => {
    vi.useRealTimers()

    const chunks = Array.from({ length: 180 }, (_, idx) => ({
      id: `chunk-${idx}`,
      index: idx,
      text: `Đoạn nội dung số ${idx}`,
    }))

    const { container } = render(
      <VirtualChunkList
        items={chunks}
        itemKey={(c) => c.id}
        estimateItemHeight={60}
        maxHeight={300}
        overscan={4}
        renderItem={(c) => <div>{c.text}</div>}
      />,
    )

    const region = container.querySelector("[data-virtualized='true']") as HTMLDivElement
    expect(region).not.toBeNull()
    expect(Number(region.dataset.totalItems)).toBe(180)
    // 300/60 + 4*2 = 13 items mounted thay vì toàn bộ 180 items
    expect(Number(region.dataset.renderedItems)).toBeLessThan(25)
    expect(screen.getByText("Đoạn nội dung số 0")).toBeInTheDocument()
    expect(screen.queryByText("Đoạn nội dung số 150")).toBeNull()

    // Cuộn sâu xuống vùng chunk #150
    act(() => {
      Object.defineProperty(region, "scrollTop", { value: 150 * 60, writable: true })
      fireEvent.scroll(region)
    })

    await waitFor(() => {
      expect(screen.getByText("Đoạn nội dung số 150")).toBeInTheDocument()
    })
    expect(screen.queryByText("Đoạn nội dung số 0")).toBeNull()
  })

  it("VirtualChunkList captures the latest scrollTop during rapid same-frame scroll bursts and resets scrollTop after filter toggle", () => {
    vi.useRealTimers()

    const rafQueue: Array<FrameRequestCallback> = []
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((cb) => {
      rafQueue.push(cb)
      return rafQueue.length
    })
    vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => {})

    const chunks = Array.from({ length: 180 }, (_, idx) => ({
      id: `chunk-${idx}`,
      index: idx,
      text: `Đoạn nhanh số ${idx}`,
    }))

    const { container, rerender } = render(
      <VirtualChunkList
        items={chunks}
        itemKey={(c) => c.id}
        estimateItemHeight={60}
        maxHeight={300}
        overscan={4}
        virtualizeThreshold={30}
        renderItem={(c) => <div>{c.text}</div>}
      />,
    )

    const region = container.querySelector("[data-virtualized='true']") as HTMLDivElement
    expect(region).not.toBeNull()

    // P1: Kéo nhanh nhiều sự kiện scroll trong cùng 1 frame 16ms trước khi rAF chạy
    act(() => {
      Object.defineProperty(region, "scrollTop", { value: 60, writable: true, configurable: true })
      fireEvent.scroll(region)
      Object.defineProperty(region, "scrollTop", { value: 3600, writable: true, configurable: true })
      fireEvent.scroll(region)
      Object.defineProperty(region, "scrollTop", { value: 150 * 60, writable: true, configurable: true })
      fireEvent.scroll(region)
    })

    // Chỉ lên lịch 1 rAF và lấy đúng vị trí scrollTop cuối cùng (150 * 60)
    expect(rafQueue).toHaveLength(1)
    act(() => {
      rafQueue.shift()?.(16)
    })

    expect(screen.getByText("Đoạn nhanh số 150")).toBeInTheDocument()
    expect(screen.queryByText("Đoạn nhanh số 0")).toBeNull()

    // P2: Lọc danh sách xuống <= virtualizeThreshold (5 items) rồi bỏ lọc về lại 180 items
    rerender(
      <VirtualChunkList
        items={chunks.slice(0, 5)}
        itemKey={(c) => c.id}
        estimateItemHeight={60}
        maxHeight={300}
        overscan={4}
        virtualizeThreshold={30}
        renderItem={(c) => <div>{c.text}</div>}
      />,
    )
    expect(container.querySelector("[data-virtualized='true']")).toBeNull()
    expect(screen.getByText("Đoạn nhanh số 0")).toBeInTheDocument()

    rerender(
      <VirtualChunkList
        items={chunks}
        itemKey={(c) => c.id}
        estimateItemHeight={60}
        maxHeight={300}
        overscan={4}
        virtualizeThreshold={30}
        renderItem={(c) => <div>{c.text}</div>}
      />,
    )
    // Khi quay lại chế độ ảo hóa, scrollTop phải reset về 0 -> phần đầu danh sách hiển thị ngay không bị trống
    expect(container.querySelector("[data-virtualized='true']")).not.toBeNull()
    expect(screen.getByText("Đoạn nhanh số 0")).toBeInTheDocument()
    expect(screen.queryByText("Đoạn nhanh số 150")).toBeNull()
  })

  it("WindowedChunkFeed anchors directly around target chunk #120 in a 160-chunk document and expands on demand", () => {
    vi.useRealTimers()

    const chunks = Array.from({ length: 160 }, (_, idx) => ({
      id: `c-${idx}`,
      index: idx,
      text: `Chunk nội dung #${idx}`,
    }))

    const { container } = render(
      <WindowedChunkFeed
        items={chunks}
        itemKey={(c) => c.id}
        initialWindow={20}
        step={20}
        anchorIndex={120}
        renderItem={(c) => <div>{c.text}</div>}
      />,
    )

    const feed = container.querySelector("[data-windowed-feed='true']") as HTMLDivElement
    expect(Number(feed.dataset.totalItems)).toBe(160)
    expect(Number(feed.dataset.renderedItems)).toBe(20)
    // Mở ngay quanh chunk #120 mà không cần render 110 chunk đầu
    expect(screen.getByText("Chunk nội dung #120")).toBeInTheDocument()
    expect(screen.queryByText("Chunk nội dung #0")).toBeNull()

    // Bấm nút mở rộng đoạn tiếp theo -> tăng từ 20 lên 40 đoạn
    fireEvent.click(screen.getByRole("button", { name: /Hiển thị thêm đoạn tiếp theo/i }))
    expect(Number(feed.dataset.renderedItems)).toBe(40)
    expect(screen.getByText("Chunk nội dung #145")).toBeInTheDocument()
  })
})
