type MarkdownSection = {
  depth: 2 | 3
  title: string
  id: string
  parents: string[]
  text: string
}

type MarkdownPage = {
  intro: string
  sections: MarkdownSection[]
}

function slugify(text: string) {
  return text
    .toLowerCase()
    .trim()
    .replace(/[^\p{L}\p{N}\s_-]/gu, '')
    .replace(/\s/g, '-')
}

function inlineText(markdown: string) {
  return markdown
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\[[^\]]*\]/g, '$1')
    .replace(/\[([^\]]+)\]/g, '$1')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\\([\\`*_|[\]()#>])/g, '$1')
    .replace(/[`*]|\b_|_\b/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

function lineText(line: string) {
  if (/^[\s|:]*-{3,}/.test(line)) return ''
  return inlineText(
    line
      .replace(/^\s*>\s?/, '')
      .replace(/^\s*(?:[-*+]|\d+\.)\s+/, '')
      .replace(/\s*\|\s*/g, ' '),
  )
}

function parseMarkdownPage(markdown: string): MarkdownPage {
  const sections: MarkdownSection[] = []
  const intro: string[] = []
  const used = new Map<string, number>()
  let fence: string | null = null
  let h2 = ''
  let current: { section: MarkdownSection; lines: string[] } | null = null

  const flush = () => {
    if (!current) return
    current.section.text = current.lines.filter(Boolean).join(' ')
    sections.push(current.section)
  }

  for (const line of markdown.split('\n')) {
    const marker = /^\s*(`{3,}|~{3,})/.exec(line)?.[1]
    if (fence !== null) {
      if (marker && line.trim().startsWith(fence)) fence = null
      continue
    }
    if (marker) {
      fence = marker
      continue
    }
    const heading = /^(#{1,6}) (.+)$/.exec(line)
    if (heading?.[1] && heading[2]) {
      const depth = heading[1].length
      if (depth === 1) continue
      const title = inlineText(heading[2].replace(/\s#+\s*$/, ''))
      const base = slugify(title)
      const count = used.get(base) ?? 0
      used.set(base, count + 1)
      if (depth > 3) {
        current?.lines.push(title)
        continue
      }
      flush()
      if (depth === 2) h2 = title
      current = {
        section: {
          depth: depth === 2 ? 2 : 3,
          title,
          id: count === 0 ? base : `${base}-${count}`,
          parents: depth === 3 && h2 ? [h2] : [],
          text: '',
        },
        lines: [],
      }
      continue
    }
    const text = lineText(line)
    if (current) current.lines.push(text)
    else intro.push(text)
  }
  flush()
  return { intro: intro.filter(Boolean).join(' '), sections }
}

export { inlineText, parseMarkdownPage, slugify }
export type { MarkdownPage, MarkdownSection }
