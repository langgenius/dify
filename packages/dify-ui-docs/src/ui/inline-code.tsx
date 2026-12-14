import type { SyntaxToken } from '../data/syntax'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { InsidePreContext } from './code-block'

function InlineCode({ className, ...props }: React.ComponentProps<'code'>) {
  return (
    <code
      className={cn(
        'docs-inline-code rounded-md bg-background-section-burn box-decoration-clone px-1 py-0.5 wrap-anywhere text-text-primary in-[a]:text-current',
        className,
      )}
      {...props}
    />
  )
}

type PositionedToken = SyntaxToken & {
  offset: number
}

type SyntaxLine = {
  offset: number
  tokens: PositionedToken[]
}

function positionTokens(tokens: SyntaxToken[]): PositionedToken[] {
  const positioned: PositionedToken[] = []
  let offset = 0
  for (const token of tokens) {
    if (token.text.length === 0) continue
    positioned.push({ ...token, offset })
    offset += token.text.length
  }
  return positioned
}

function splitSyntaxLines(tokens: SyntaxToken[]): SyntaxLine[] {
  if (tokens.length === 0) return []
  const lines: SyntaxLine[] = [{ offset: 0, tokens: [] }]
  let offset = 0
  for (const token of tokens) {
    const parts = token.text.split('\n')
    for (const [index, part] of parts.entries()) {
      if (index > 0) {
        offset += 1
        lines.push({ offset, tokens: [] })
      }
      if (part.length > 0) {
        lines.at(-1)?.tokens.push({ text: part, color: token.color, offset })
        offset += part.length
      }
    }
  }
  return lines
}

function renderTokens(tokens: PositionedToken[]) {
  return tokens.map((token) => (
    <span key={token.offset} style={{ color: `var(--docs-syntax-${token.color})` }}>
      {token.text}
    </span>
  ))
}

type SyntaxCodeProps = Omit<React.ComponentProps<'code'>, 'children'> & {
  tokens: SyntaxToken[]
}

function SyntaxCode({ tokens, className, ...props }: SyntaxCodeProps) {
  const insidePre = React.use(InsidePreContext)
  if (insidePre) {
    const lines = splitSyntaxLines(tokens)
    return (
      <code className={cn('text-(--docs-syntax-plain)', className)} {...props}>
        {lines.map((line, lineIndex) => (
          <span key={line.offset} className="line">
            {renderTokens(line.tokens)}
            {lineIndex < lines.length - 1 && '\n'}
          </span>
        ))}
      </code>
    )
  }
  return (
    <code className={cn('docs-inline-code text-(--docs-syntax-plain)', className)} {...props}>
      {renderTokens(positionTokens(tokens))}
    </code>
  )
}

export { InlineCode, SyntaxCode }
