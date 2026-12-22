const syntaxColors = [
  'plain',
  'punctuation',
  'comment',
  'keyword',
  'string',
  'function',
  'tag',
  'attribute',
  'constant',
  'type',
] as const

type SyntaxColor = (typeof syntaxColors)[number]

type SyntaxToken = {
  text: string
  color: SyntaxColor
}

export { syntaxColors }

export type { SyntaxColor, SyntaxToken }
