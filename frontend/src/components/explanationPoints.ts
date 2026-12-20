export interface ExplanationPoint {
  title: string
  body: string
}

// Keep wrapped lines with their list item. A paragraph without list markers
// remains readable when a custom skill uses ordinary Markdown paragraphs.
export function explanationPoints(text: string, breakdown = false): ExplanationPoint[] {
  const entries: string[] = []
  let current = ''
  const flush = () => {
    if (current) entries.push(current)
    current = ''
  }
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim()
    if (!line) {
      flush()
      continue
    }
    const marker = /^(?:[-*+•·]\s+|\d+[、.)）]\s*|#{3,6}\s+)/.exec(line)
    const content = line.slice(marker?.[0].length ?? 0).trim()
    const continuation = breakdown && /^(?:\*\*)?通俗解释[：:]/.test(content)
    if (!continuation && (marker || (breakdown && /^(?:\*\*)?原文要点[：:]/.test(line)))) flush()
    current += (current ? '\n' : '') + content
  }
  flush()
  return entries.map(entry => {
    if (breakdown) {
      const pair = /^(.+?)(?:\s*→\s*|\n(?=(?:\*\*)?通俗解释[：:]))(.+)$/s.exec(entry)
      if (pair) {
        const title = pair[1].replace(/^(?:\*\*)?原文要点[：:](?:\*\*)?\s*/, '').trim()
        const body = pair[2].replace(/^(?:\*\*)?通俗解释[：:](?:\*\*)?\s*/, '').trim()
        if (title && body) return { title, body }
      }
    }
    const lead = /^\*\*(.+?)\*\*[：:\s]*(.+)$/s.exec(entry)
    return lead ? { title: lead[1], body: lead[2] } : { title: '', body: entry }
  })
}
