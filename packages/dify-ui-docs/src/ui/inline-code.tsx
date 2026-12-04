import type * as React from 'react'
import type { SyntaxToken } from '../data/syntax'
import { cn } from '@langgenius/dify-ui/cn'

function InlineCode({ className, ...props }: React.ComponentProps<'code'>) {
  return (
    <code
      className={cn(
        'docs-inline-code rounded-md bg-background-section-burn box-decoration-clone px-1 py-0.5 wrap-anywhere text-text-primary [a_&]:text-current',
        className,
      )}
      {...props}
    />
  )
}

type SyntaxCodeProps = Omit<React.ComponentProps<'code'>, 'children'> & {
  tokens: SyntaxToken[]
}

function SyntaxCode({ tokens, className, ...props }: SyntaxCodeProps) {
  return (
    <code className={cn('docs-inline-code text-(--docs-syntax-plain)', className)} {...props}>
      {tokens.map((token, index) => (
        <span key={index} style={{ color: `var(--docs-syntax-${token.color})` }}>
          {token.text}
        </span>
      ))}
    </code>
  )
}

export { InlineCode, SyntaxCode }
