import { fireEvent, render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { CitationMarkdown } from "../CitationMarkdown"
import { useAppStore } from "@/store/app-store"

describe("CitationMarkdown", () => {
  beforeEach(() => {
    useAppStore.setState({ activeCitation: null })
  })

  it("normalizes [Tài liệu 1: ...] and [Nguồn web 2] into clickable citation chips", () => {
    render(
      <CitationMarkdown
        content="Theo [Tài liệu 1: Thông tư 104] và [Nguồn web 2], mức thuế giữ nguyên."
        citationCount={2}
      />,
    )

    const chip1 = screen.getByRole("button", { name: "Mở nguồn trích dẫn 1" })
    const chip2 = screen.getByRole("button", { name: "Mở nguồn trích dẫn 2" })
    expect(chip1).toHaveTextContent("1")
    expect(chip2).toHaveTextContent("2")
  })

  it("blocks fake citation pills when ref index exceeds citationCount (e.g. [636])", () => {
    render(
      <CitationMarkdown
        content="Mục [1] hợp lệ nhưng số thứ tự [636] trong văn bản không phải trích dẫn."
        citationCount={3}
      />,
    )

    expect(screen.getByRole("button", { name: "Mở nguồn trích dẫn 1" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Mở nguồn trích dẫn 636" })).not.toBeInTheDocument()
    expect(screen.getByText(/\[636\]/)).toBeInTheDocument()
  })

  it("blocks all citation pills when citationCount is 0", () => {
    render(<CitationMarkdown content="Danh sách gồm [1] và [2]." citationCount={0} />)

    expect(screen.queryByRole("button", { name: /Mở nguồn trích dẫn/ })).not.toBeInTheDocument()
    expect(screen.getByText(/\[1\]/)).toBeInTheDocument()
  })

  it("sets activeCitation in store and dispatches studio-context-tab event on chip click", () => {
    const dispatchSpy = vi.spyOn(window, "dispatchEvent")
    render(<CitationMarkdown content="Nội dung trích dẫn [2]." citationCount={3} />)

    fireEvent.click(screen.getByRole("button", { name: "Mở nguồn trích dẫn 2" }))

    expect(useAppStore.getState().activeCitation).toBe(2)
    expect(dispatchSpy).toHaveBeenCalledWith(
      expect.objectContaining({ type: "studio-context-tab" }),
    )
    dispatchSpy.mockRestore()
  })

  it("cleans raw LaTeX expressions into readable math symbols", () => {
    render(
      <CitationMarkdown
        content={"Công thức: \\frac{1}{2} + \\sqrt{x} và x^2 \\perp y."}
        citationCount={0}
      />,
    )

    expect(screen.getByText(/1\/2/)).toBeInTheDocument()
    expect(screen.getByText(/√x/)).toBeInTheDocument()
    expect(screen.getByText(/x² ⊥ y/)).toBeInTheDocument()
  })

  it("renders fenced code blocks with copy button", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    })

    render(
      <CitationMarkdown
        content={"```python\nprint('hello')\n```"}
        citationCount={0}
      />,
    )

    const copyBtn = screen.getByRole("button", { name: "Sao chép đoạn mã" })
    fireEvent.click(copyBtn)
    expect(writeText).toHaveBeenCalledWith("print('hello')")
  })

  it("preserves {id}, item_1, x^2, and [1] verbatim inside fenced code blocks and inline code", () => {
    const md = [
      "Biến `item_1`, `{id}` và `arr[1]` không bị đổi, nhưng trích dẫn [1] ngoài code vẫn hoạt động.",
      "",
      "```ts",
      "const obj = {id};",
      "const item_1 = arr[1] + x^2;",
      "```",
    ].join("\n")

    render(<CitationMarkdown content={md} citationCount={2} />)

    expect(screen.getByRole("button", { name: "Mở nguồn trích dẫn 1" })).toBeInTheDocument()
    expect(screen.getByText("item_1")).toBeInTheDocument()
    expect(screen.getByText("{id}")).toBeInTheDocument()
    expect(screen.getByText("arr[1]")).toBeInTheDocument()
    expect(screen.getByText(/const obj = \{id\};/)).toBeInTheDocument()
    expect(screen.getByText(/const item_1 = arr\[1\] \+ x\^2;/)).toBeInTheDocument()
  })

  it("closes CRLF (\\r\\n) fenced code blocks cleanly without swallowing following citation prose", () => {
    const crlfMd = "```js\r\nconst item_1 = [1];\r\n```\r\n\r\nĐoạn văn sau code có trích dẫn [1]."
    render(<CitationMarkdown content={crlfMd} citationCount={2} />)

    expect(screen.getByText(/const item_1 = \[1\];/)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Mở nguồn trích dẫn 1" })).toBeInTheDocument()
  })
})
