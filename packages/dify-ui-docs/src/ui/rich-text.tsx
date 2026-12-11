import type * as React from 'react'
import type { RichText, RichTextInline } from '../data/rich-text'
import { inlineToMarkdown } from '../pipeline/rich-text'
import { InlineCode } from './inline-code'
import { TextLink } from './link'

function uniqueKey(counts: Map<string, number>, base: string): string {
  const count = counts.get(base) ?? 0
  counts.set(base, count + 1)
  return `${count}:${base}`
}

function Inline({ nodes }: { nodes: RichTextInline[] }) {
  const seen = new Map<string, number>()
  return nodes.map((node): React.ReactNode => {
    if (node.type === 'text') return node.value
    if (node.type === 'code') {
      return <InlineCode key={uniqueKey(seen, `code:${node.value}`)}>{node.value}</InlineCode>
    }
    if (node.type === 'strong') {
      return (
        <strong
          key={uniqueKey(seen, `strong:${inlineToMarkdown(node.children)}`)}
          className="font-semibold text-text-primary"
        >
          <Inline nodes={node.children} />
        </strong>
      )
    }
    return (
      <TextLink
        key={uniqueKey(seen, `link:${node.href}:${inlineToMarkdown(node.children)}`)}
        href={node.href}
      >
        <Inline nodes={node.children} />
      </TextLink>
    )
  })
}

function RichTextInlineView({ value }: { value: RichTextInline[] }) {
  return <Inline nodes={value} />
}

function RichTextView({ value, className }: { value: RichText; className?: string }) {
  const seen = new Map<string, number>()
  return value.map((paragraph) => (
    <p key={uniqueKey(seen, inlineToMarkdown(paragraph))} className={className}>
      <Inline nodes={paragraph} />
    </p>
  ))
}

export { RichTextInlineView, RichTextView }
