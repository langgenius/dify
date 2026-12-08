import type { RichText, RichTextInline } from '../data/rich-text'

const inlinePattern =
  /`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)\s]+)\)|\{@link\s+([^}\s]+)(?:\s[^}]*)?\}|(<\/?[A-Z][\w.]*(?:\s*\/)?>)/g

function parseInline(text: string): RichTextInline[] {
  const nodes: RichTextInline[] = []
  let cursor = 0
  for (const match of text.matchAll(inlinePattern)) {
    if (match.index > cursor) nodes.push({ type: 'text', value: text.slice(cursor, match.index) })
    const [, code, strong, label, href, link, jsxTag] = match
    if (code !== undefined) nodes.push({ type: 'code', value: code })
    else if (strong !== undefined) nodes.push({ type: 'strong', children: parseInline(strong) })
    else if (label !== undefined && href !== undefined)
      nodes.push({ type: 'link', href, children: parseInline(label) })
    else if (link !== undefined) nodes.push({ type: 'code', value: link })
    else if (jsxTag !== undefined) nodes.push({ type: 'code', value: jsxTag })
    cursor = match.index + match[0].length
  }
  if (cursor < text.length) nodes.push({ type: 'text', value: text.slice(cursor) })
  return nodes
}

function parseRichText(markdown: string): RichText {
  return markdown
    .split(/\n\s*\n/)
    .map((paragraph) =>
      paragraph
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
        .join(' '),
    )
    .filter(Boolean)
    .map(parseInline)
}

function inlineToMarkdown(nodes: RichTextInline[]): string {
  return nodes
    .map((node) => {
      if (node.type === 'text') return node.value
      if (node.type === 'code') return `\`${node.value}\``
      if (node.type === 'strong') return `**${inlineToMarkdown(node.children)}**`
      return `[${inlineToMarkdown(node.children)}](${node.href})`
    })
    .join('')
}

function richTextToMarkdown(text: RichText, separator = '\n\n') {
  return text.map(inlineToMarkdown).join(separator)
}

export { inlineToMarkdown, parseInline, parseRichText, richTextToMarkdown }
