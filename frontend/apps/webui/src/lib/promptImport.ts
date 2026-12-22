import type { MarkdownHeading } from '@/types/lunia'

/** Maximum size for imported Markdown / plain-text prompt files (512 KB). */
export const MAX_PROMPT_IMPORT_BYTES = 512 * 1024

export const ALLOWED_PROMPT_EXTENSIONS = ['.md', '.txt'] as const

export interface PromptImportSuccess {
  ok: true
  fileName: string
  content: string
  byteLength: number
}

export interface PromptImportFailure {
  ok: false
  error: string
}

export type PromptImportResult = PromptImportSuccess | PromptImportFailure

export function isSupportedPromptFileName(name: string): boolean {
  const lower = name.trim().toLowerCase()
  return ALLOWED_PROMPT_EXTENSIONS.some((ext) => lower.endsWith(ext))
}

/** Validates raw bytes as clean UTF-8 text and normalizes BOM / line endings. */
export function decodeAndValidatePromptBytes(
  fileName: string,
  bytes: Uint8Array,
): PromptImportResult {
  if (!isSupportedPromptFileName(fileName)) {
    return { ok: false, error: '仅支持导入 .md 或 .txt 文本文件' }
  }
  if (bytes.byteLength === 0) {
    return { ok: false, error: '文件内容为空，未导入草稿' }
  }
  if (bytes.byteLength > MAX_PROMPT_IMPORT_BYTES) {
    const limitKb = Math.round(MAX_PROMPT_IMPORT_BYTES / 1024)
    return { ok: false, error: `文件超过大小上限（最大 ${limitKb} KB）` }
  }

  // Fast binary detection: NUL bytes never appear in valid Markdown/text prompts
  for (let i = 0; i < bytes.byteLength; i++) {
    if (bytes[i] === 0x00) {
      return { ok: false, error: '检测到二进制内容，请选择纯文本 .md / .txt 文件' }
    }
  }

  let decoded: string
  try {
    decoded = new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  } catch {
    return { ok: false, error: '文件不是有效的 UTF-8 文本编码，无法导入' }
  }

  // Strip UTF-8 BOM and normalize CRLF / CR to LF
  const normalized = decoded.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n')

  // Reject files dominated by non-printable ASCII control characters (other than \t, \n)
  let controlCount = 0
  for (let i = 0; i < normalized.length; i++) {
    const code = normalized.charCodeAt(i)
    if (code < 32 && code !== 9 && code !== 10) {
      controlCount += 1
    }
  }
  if (controlCount > 0 && controlCount / normalized.length > 0.02) {
    return { ok: false, error: '文件包含异常控制字符，不是有效的提示词文本' }
  }

  if (!normalized.trim()) {
    return { ok: false, error: '文件仅包含空白字符，未导入草稿' }
  }

  return {
    ok: true,
    fileName,
    content: normalized,
    byteLength: bytes.byteLength,
  }
}

export async function readPromptImportFile(file: File): Promise<PromptImportResult> {
  if (!isSupportedPromptFileName(file.name)) {
    return { ok: false, error: '仅支持导入 .md 或 .txt 文本文件' }
  }
  if (file.size === 0) {
    return { ok: false, error: '文件内容为空，未导入草稿' }
  }
  if (file.size > MAX_PROMPT_IMPORT_BYTES) {
    const limitKb = Math.round(MAX_PROMPT_IMPORT_BYTES / 1024)
    return { ok: false, error: `文件超过大小上限（最大 ${limitKb} KB）` }
  }
  try {
    const buffer = await file.arrayBuffer()
    return decodeAndValidatePromptBytes(file.name, new Uint8Array(buffer))
  } catch {
    return { ok: false, error: '读取本地文件失败，请重试' }
  }
}

/** Extracts ATX Markdown headings (# ~ ###) with 1-based line numbers, skipping fenced code blocks. */
export function extractMarkdownHeadings(content: string): MarkdownHeading[] {
  const headings: MarkdownHeading[] = []
  const lines = content.split('\n')
  let inFence = false

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    const trimmed = line.trim()
    if (/^(`{3,}|~{3,})/.test(trimmed)) {
      inFence = !inFence
      continue
    }
    if (inFence) continue

    const match = trimmed.match(/^(#{1,3})\s+(.+?)\s*#*$/)
    if (match) {
      const text = match[2].trim()
      if (text) {
        headings.push({
          level: match[1].length as 1 | 2 | 3,
          text,
          line: i + 1,
        })
      }
    }
  }
  return headings
}
