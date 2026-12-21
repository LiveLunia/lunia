export interface HighlightToken {
  kind: 'plain' | 'tag' | 'attr' | 'string' | 'comment' | 'number' | 'punct'
  text: string
}

/**
 * Lightweight, XSS-safe tokenizer for Lunia XMLite raw responses.
 * Preserves 100% of original whitespace, newlines, and characters for faithful copy & selection.
 */
export function highlightXmlite(source: string): HighlightToken[] {
  if (!source) return []
  const tokens: HighlightToken[] = []
  const pattern =
    /(<!--[\s\S]*?-->|---[^\n]*---|<\/?[A-Za-z_][\w:-]*(?:\s+[^<>]*)?\/?>|#[0-9]+)/g

  let cursor = 0
  let match: RegExpExecArray | null

  while ((match = pattern.exec(source)) !== null) {
    if (match.index > cursor) {
      tokens.push({ kind: 'plain', text: source.slice(cursor, match.index) })
    }

    const full = match[0]
    if (full.startsWith('<!--') || full.startsWith('---')) {
      tokens.push({ kind: 'comment', text: full })
    } else if (full.startsWith('#')) {
      tokens.push({ kind: 'number', text: full })
    } else if (full.startsWith('<')) {
      // Split <tag attr="val"> into punct + tag + attributes
      const tagMatch = full.match(/^(<\/?)([A-Za-z_][\w:-]*)([\s\S]*?)(\/?>)$/)
      if (tagMatch) {
        const [, open, name, attrs, close] = tagMatch
        tokens.push({ kind: 'punct', text: open })
        tokens.push({ kind: 'tag', text: name })
        if (attrs) {
          const attrPattern = /([A-Za-z_][\w:-]*)(=)("[^"]*"|'[^']*')/g
          let ac = 0
          let am: RegExpExecArray | null
          while ((am = attrPattern.exec(attrs)) !== null) {
            if (am.index > ac) tokens.push({ kind: 'plain', text: attrs.slice(ac, am.index) })
            tokens.push({ kind: 'attr', text: am[1] })
            tokens.push({ kind: 'punct', text: am[2] })
            tokens.push({ kind: 'string', text: am[3] })
            ac = am.index + am[0].length
          }
          if (ac < attrs.length) tokens.push({ kind: 'plain', text: attrs.slice(ac) })
        }
        tokens.push({ kind: 'punct', text: close })
      } else {
        tokens.push({ kind: 'tag', text: full })
      }
    }

    cursor = match.index + full.length
  }

  if (cursor < source.length) {
    tokens.push({ kind: 'plain', text: source.slice(cursor) })
  }

  return tokens
}

/**
 * Lightweight, XSS-safe tokenizer for JSON payloads (e.g., ZoomModal request snapshot).
 */
export function highlightJson(source: string): HighlightToken[] {
  if (!source) return []
  const tokens: HighlightToken[] = []
  const pattern =
    /("(?:\\u[\da-fA-F]{4}|\\[^u]|[^\\"])*")(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|[{}\[\],:]/g

  let cursor = 0
  let match: RegExpExecArray | null

  while ((match = pattern.exec(source)) !== null) {
    if (match.index > cursor) {
      tokens.push({ kind: 'plain', text: source.slice(cursor, match.index) })
    }
    const [full, str, colon, kw] = match
    if (str !== undefined) {
      if (colon !== undefined) {
        tokens.push({ kind: 'attr', text: str })
        tokens.push({ kind: 'punct', text: colon })
      } else {
        tokens.push({ kind: 'string', text: str })
      }
    } else if (kw !== undefined) {
      tokens.push({ kind: 'tag', text: full })
    } else if (/^[{}\[\],:]$/.test(full)) {
      tokens.push({ kind: 'punct', text: full })
    } else {
      tokens.push({ kind: 'number', text: full })
    }
    cursor = match.index + full.length
  }

  if (cursor < source.length) {
    tokens.push({ kind: 'plain', text: source.slice(cursor) })
  }
  return tokens
}
