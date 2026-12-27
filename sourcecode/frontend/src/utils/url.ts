function hasControlChar(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i)
    if (code <= 0x1f || code === 0x7f) return true
  }
  return false
}

/**
 * Kiểm tra và chuẩn hóa URL nguồn bên ngoài, chỉ cho phép giao thức `http:` hoặc `https:`.
 * Trả về `null` nếu URL trống, sai định dạng, chứa ký tự điều khiển, hoặc sử dụng giao thức
 * không an toàn (như `javascript:`, `data:`, `vbscript:`, `file:`).
 */
export function toSafeHttpUrl(raw?: string | null): string | null {
  if (typeof raw !== "string") return null
  const trimmed = raw.trim()
  if (!trimmed || hasControlChar(trimmed)) return null
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null
    }
    return parsed.href
  } catch {
    return null
  }
}
