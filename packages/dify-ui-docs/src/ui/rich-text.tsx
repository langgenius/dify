import type * as React from 'react'
import type { RichText, RichTextInline } from '../data/rich-text'
import { InlineCode } from './inline-code'
import { TextLink } from './link'

function Inline({ nodes }: { nodes: RichTextInline[] }) {
  return nodes.map((node, index): React.ReactNode => {
    if (node.type === 'text') return node.value
    if (node.type === 'code') return <InlineCode key={index}>{node.value}</InlineCode>
    if (node.type === 'strong') {
      return (
        <strong key={index} className="font-semibold text-text-primary">
          <Inline nodes={node.children} />
        </strong>
      )
    }
    return (
      <TextLink key={index} href={node.href}>
        <Inline nodes={node.children} />
      </TextLink>
    )
  })
}

function RichTextInlineView({ value }: { value: RichTextInline[] }) {
  return <Inline nodes={value} />
}

function RichTextView({ value, className }: { value: RichText; className?: string }) {
  return value.map((paragraph, index) => (
    <p key={index} className={className}>
      <Inline nodes={paragraph} />
    </p>
  ))
}

export { RichTextInlineView, RichTextView }
