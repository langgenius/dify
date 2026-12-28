import type { MarkdownProps } from '@/app/components/base/markdown'
import { visit } from 'unist-util-visit'
import { Markdown } from '@/app/components/base/markdown'

// Convert only GFM tasks before they become HTML inputs. Raw inputs stay blocked.
function remarkTaskMarkers() {
  return (tree: Parameters<typeof visit>[0]) => {
    visit(tree, 'listItem', (node) => {
      const item = node as {
        checked?: boolean | null
        children: { type: string; children: unknown[] }[]
      }
      const first = item.children[0]
      if (typeof item.checked !== 'boolean' || first?.type !== 'paragraph') return
      first.children.unshift({ type: 'text', value: item.checked ? '☑ ' : '☐ ' })
      item.checked = null
    })
  }
}

const remarkPlugins = [remarkTaskMarkers]

// Exchanges are read-only. Only the dedicated authorization and file components
// can offer actions or load resources supplied by a called Agent.
const disallowedElements = ['button', 'form', 'input', 'textarea', 'video', 'audio', 'source']
const components: MarkdownProps['customComponents'] = {
  a: ({ children }) => <span>{children}</span>,
  p: ({ children }) => <p>{children}</p>,
  img: ({ alt }) => <span>{alt}</span>,
  strong: ({ children }) => <strong>{children}</strong>,
  li: ({ children }) => <li>{children}</li>,
  code: ({ children }) => <code>{children}</code>,
  table: ({ children }) => <table>{children}</table>,
  th: ({ children }) => <th scope="col">{children}</th>,
  td: ({ children }) => <td className="text-xs! text-inherit!">{children}</td>,
}

// Preserve structured payloads verbatim, even when a field contains Markdown.
function isStructuredPayload(text: string) {
  const first = text.trimStart()[0]
  if (first !== '{' && first !== '[') return false
  try {
    JSON.parse(text)
    return true
  } catch {
    return false
  }
}

export function renderExchangeMarkdown(text: string) {
  if (!text.trim() || isStructuredPayload(text)) return text

  return (
    <Markdown
      content={text}
      mode="static"
      className="system-xs-regular! text-inherit! [&_code]:text-xs! [&>div]:space-y-1"
      remarkPlugins={remarkPlugins}
      customComponents={components}
      customDisallowedElements={disallowedElements}
    />
  )
}
