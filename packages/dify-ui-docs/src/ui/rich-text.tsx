import type * as React from 'react'
import type { RichText, RichTextInline } from '../data/rich-text'

function Inline({ nodes }: { nodes: RichTextInline[] }) {
  return nodes.map((node, index): React.ReactNode => {
    if (node.type === 'text') return node.value
    if (node.type === 'code') return <code key={index}>{node.value}</code>
    if (node.type === 'strong') {
      return (
        <strong key={index}>
          <Inline nodes={node.children} />
        </strong>
      )
    }
    return (
      <a key={index} href={node.href}>
        <Inline nodes={node.children} />
      </a>
    )
  })
}

function RichTextView({ value }: { value: RichText }) {
  return value.map((paragraph, index) => (
    <p key={index}>
      <Inline nodes={paragraph} />
    </p>
  ))
}

export { RichTextView }
