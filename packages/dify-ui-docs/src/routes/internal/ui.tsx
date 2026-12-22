import type { ApiPartView, ApiPropView } from '../../data/api-reference'
import type { SyntaxToken } from '../../data/syntax'
import type { DemoSourceFile } from '../../ui/demo'
import { Button } from '@langgenius/dify-ui/button'
import { createFileRoute, notFound } from '@tanstack/react-router'
import * as React from 'react'
import { ApiPart } from '../../ui/api-reference'
import { Callout, CalloutBody, CalloutTitle } from '../../ui/callout'
import { CodeBlock } from '../../ui/code-block'
import { CopyButton } from '../../ui/copy-button'
import { Demo, DemoPreview, DemoSource } from '../../ui/demo'
import { HeadingAnchor } from '../../ui/heading'
import { InlineCode } from '../../ui/inline-code'
import { KeyboardKeys } from '../../ui/keys'
import { DocsArticle } from '../../ui/layout'
import { TextLink } from '../../ui/link'
import { SearchTrigger } from '../../ui/search'
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
} from '../../ui/table'

export const Route = createFileRoute('/internal/ui')(
  import.meta.env.DEV
    ? {
        head: () => ({
          meta: [{ title: 'Docs UI review · Dify UI' }, { name: 'robots', content: 'noindex' }],
        }),
        component: InternalUi,
      }
    : {
        beforeLoad: () => {
          notFound({ throw: true })
        },
      },
)

type Token = [string, SyntaxToken['color']]
type CodeLine = { tokens: Token[]; className?: string }
type PositionedToken = { text: string; color: SyntaxToken['color']; offset: number }
type PositionedLine = { offset: number; tokens: PositionedToken[]; className?: string }

function positionLines(lines: CodeLine[]): PositionedLine[] {
  let offset = 0
  return lines.map((line, lineIndex) => {
    if (lineIndex > 0) offset += 1
    const lineOffset = offset
    const tokens: PositionedToken[] = []
    for (const [text, color] of line.tokens) {
      if (text.length === 0) continue
      tokens.push({ text, color, offset })
      offset += text.length
    }
    return { offset: lineOffset, tokens, className: line.className }
  })
}

function Line({ tokens, className }: { tokens: PositionedToken[]; className?: string }) {
  return (
    <span className={className ? `line ${className}` : 'line'}>
      {tokens.map((token) => (
        <span key={token.offset} style={{ color: `var(--docs-syntax-${token.color})` }}>
          {token.text}
        </span>
      ))}
    </span>
  )
}

function Code({ lines }: { lines: CodeLine[] }) {
  const positionedLines = positionLines(lines)
  return (
    <code>
      {positionedLines.map((line, index) => (
        <React.Fragment key={line.offset}>
          {index > 0 && '\n'}
          <Line tokens={line.tokens} className={line.className} />
        </React.Fragment>
      ))}
    </code>
  )
}

const shortLines = [
  {
    tokens: [
      ['import', 'keyword'],
      [' { Button } ', 'plain'],
      ['from', 'keyword'],
      [" '@langgenius/dify-ui/button'", 'string'],
    ] satisfies Token[],
  },
  { tokens: [] },
  {
    tokens: [
      ['export function ', 'keyword'],
      ['Example', 'function'],
      ['() {', 'punctuation'],
    ] satisfies Token[],
  },
  {
    tokens: [
      ['  return ', 'keyword'],
      ['<', 'punctuation'],
      ['Button', 'type'],
      [' variant', 'attribute'],
      ['=', 'punctuation'],
      ['"primary"', 'string'],
      ['>Save</', 'punctuation'],
      ['Button', 'type'],
      ['>', 'punctuation'],
    ] satisfies Token[],
    className: 'highlighted',
  },
  { tokens: [['}', 'punctuation']] satisfies Token[] },
]

const longLines = Array.from({ length: 24 }, (_, index) => ({
  tokens: [
    ['  ', 'plain'],
    ['// line ', 'comment'],
    [String(index + 1), 'constant'],
    [' of a long demo that keeps going so the collapsed preview has something to hide', 'comment'],
  ] satisfies Token[],
}))

const overflowColumns = [1, 2, 3, 4, 5, 6, 7, 8] as const

function codeNode(lines: CodeLine[], title?: string) {
  return (
    <CodeBlock title={title} data-language="tsx">
      <Code lines={lines} />
    </CodeBlock>
  )
}

const shortFile: DemoSourceFile = {
  name: 'hero.tsx',
  lines: shortLines.length,
  code: codeNode(shortLines),
}
const longFile: DemoSourceFile = {
  name: 'long.tsx',
  lines: longLines.length,
  code: codeNode(longLines),
}

function tokens(text: string, color: SyntaxToken['color'] = 'type'): SyntaxToken[] {
  return [{ text, color }]
}

function prop(overrides: Partial<ApiPropView> & Pick<ApiPropView, 'name'>): ApiPropView {
  return {
    type: 'boolean',
    typeTokens: tokens('boolean'),
    default: null,
    defaultTokens: null,
    description: [[{ type: 'text', value: `Describes ${overrides.name}.` }]],
    required: false,
    deprecated: false,
    ...overrides,
  }
}

const samplePart: ApiPartView = {
  name: 'SampleTrigger',
  description: [
    [
      { type: 'text', value: 'Opens the sample popup. Renders a ' },
      { type: 'code', value: '<button>' },
      { type: 'text', value: ' element.' },
    ],
  ],
  props: [
    prop({
      name: 'variant',
      type: "'primary' | 'secondary'",
      typeTokens: [
        { text: "'primary'", color: 'string' },
        { text: ' | ', color: 'punctuation' },
        { text: "'secondary'", color: 'string' },
      ],
      default: "'secondary'",
      defaultTokens: tokens("'secondary'", 'string'),
    }),
    prop({ name: 'value', required: true, description: [] }),
    prop({
      name: 'onValueChange',
      type: '(value: string, eventDetails: SampleChangeEventDetails) => void',
      typeTokens: [
        { text: '(', color: 'punctuation' },
        { text: 'value', color: 'plain' },
        { text: ': ', color: 'punctuation' },
        { text: 'string', color: 'type' },
        { text: ', ', color: 'punctuation' },
        { text: 'eventDetails', color: 'plain' },
        { text: ': ', color: 'punctuation' },
        { text: 'SampleChangeEventDetails', color: 'type' },
        { text: ') => ', color: 'punctuation' },
        { text: 'void', color: 'type' },
      ],
      deprecated: true,
    }),
  ],
  combinations: [],
  inherited: {
    part: 'Sample.Trigger',
    url: 'https://base-ui.com/react/components/dialog#trigger',
    props: [
      prop({ name: 'nativeButton' }),
      prop({ name: 'render', type: 'ReactElement', typeTokens: tokens('ReactElement') }),
    ],
  },
  dataAttributes: [
    {
      name: 'data-popup-open',
      type: null,
      description: [[{ type: 'text', value: 'Present when the popup is open.' }]],
    },
    { name: 'data-side', type: "'top' | 'bottom'", description: [] },
  ],
  cssVariables: [
    {
      name: '--anchor-width',
      type: 'number',
      description: [[{ type: 'text', value: 'The anchor width.' }]],
    },
  ],
}

function Section({
  id,
  title,
  children,
}: {
  id: string
  title: string
  children: React.ReactNode
}) {
  return (
    <React.Fragment>
      <HeadingAnchor as="h2" id={id}>
        {title}
      </HeadingAnchor>
      {children}
    </React.Fragment>
  )
}

function InternalUi() {
  return (
    <DocsArticle
      title="Docs UI review"
      description="Every docs-internal component in every state. Not linked from navigation or search."
      toc={[
        { title: 'Callout', url: '#callout', depth: 2 },
        { title: 'Code', url: '#code', depth: 2 },
        { title: 'Demo', url: '#demo', depth: 2 },
        { title: 'API reference', url: '#api', depth: 2 },
        { title: 'SampleTrigger', url: '#sampletrigger', depth: 3 },
        { title: 'Tables', url: '#tables', depth: 2 },
        { title: 'Links and copy', url: '#links', depth: 2 },
      ]}
    >
      <Section id="callout" title="Callout">
        <Callout type="note">
          <p>
            A note with <InlineCode>inline code</InlineCode> and a{' '}
            <TextLink href="/components/dialog">link</TextLink>.
          </p>
        </Callout>
        <Callout type="tip">
          <CalloutTitle>Controlled open</CalloutTitle>
          <CalloutBody>
            <p>A tip with a title.</p>
          </CalloutBody>
        </Callout>
        <Callout type="warning">
          <p>
            A warning that wraps onto a second line when the viewport is narrow enough to need it.
          </p>
        </Callout>
        <Callout type="danger">
          <p>A danger callout.</p>
          <ul>
            <li>With a list</li>
            <li>Of two items</li>
          </ul>
        </Callout>
      </Section>
      <Section id="code" title="Code">
        <p>
          Inline <InlineCode>code</InlineCode>, inside a link:{' '}
          <TextLink href="/components/button">
            <InlineCode>Button</InlineCode>
          </TextLink>
          .
        </p>
        {codeNode(shortLines, 'example.tsx')}
        {codeNode(shortLines)}
        <CodeBlock data-language="text">
          <code>
            <span className="line">plain text without a header, copy button floats</span>
          </code>
        </CodeBlock>
      </Section>
      <Section id="demo" title="Demo">
        <Demo>
          <DemoPreview>
            <Button variant="primary">Short source</Button>
          </DemoPreview>
          <DemoSource files={[shortFile]} />
        </Demo>
        <Demo>
          <DemoPreview>
            <Button>Long source</Button>
          </DemoPreview>
          <DemoSource files={[longFile]} />
        </Demo>
        <Demo>
          <DemoPreview>
            <Button>Multiple files</Button>
          </DemoPreview>
          <DemoSource files={[shortFile, { ...longFile, name: 'data.ts' }]} />
        </Demo>
        <Demo>
          <DemoPreview>
            <Broken />
          </DemoPreview>
          <DemoSource files={[shortFile]} />
        </Demo>
      </Section>
      <Section id="api" title="API reference">
        <HeadingAnchor as="h3" id="sampletrigger">
          SampleTrigger
        </HeadingAnchor>
        <ApiPart part={samplePart} />
      </Section>
      <Section id="tables" title="Tables">
        <Table>
          <TableHead>
            <TableRow>
              <TableHeaderCell scope="col">Key</TableHeaderCell>
              <TableHeaderCell scope="col">Action</TableHeaderCell>
            </TableRow>
          </TableHead>
          <TableBody>
            <TableRow>
              <TableCell>
                <KeyboardKeys combos={[['Enter'], ['Space']]} />
              </TableCell>
              <TableCell>Activates the item.</TableCell>
            </TableRow>
            <TableRow>
              <TableCell>
                <KeyboardKeys combos={[['Shift', 'Tab']]} />
              </TableCell>
              <TableCell>Moves focus back.</TableCell>
            </TableRow>
            <TableRow>
              <TableCell>
                <KeyboardKeys combos={[['ArrowDown', 'ArrowUp']]} />
              </TableCell>
              <TableCell>Moves the highlight.</TableCell>
            </TableRow>
          </TableBody>
        </Table>
        <Table>
          <TableCaption>Overflowing table</TableCaption>
          <TableHead>
            <TableRow>
              {overflowColumns.map((column) => (
                <TableHeaderCell key={`column-${column}`} scope="col" className="min-w-40">
                  Column {column}
                </TableHeaderCell>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            <TableRow>
              {overflowColumns.map((column) => (
                <TableCell key={`value-${column}`}>Value {column}</TableCell>
              ))}
            </TableRow>
          </TableBody>
        </Table>
      </Section>
      <Section id="links" title="Links and copy">
        <p>
          <TextLink href="/components/select">Internal link</TextLink>,{' '}
          <TextLink href="https://base-ui.com/react">external link</TextLink>,{' '}
          <TextLink href="/components/dialog#api-reference">hash link</TextLink>.
        </p>
        <div className="flex items-center gap-4">
          <CopyButton text="text-primary" aria-label="Copy text-primary" />
          <SearchTrigger variant="field" />
          <SearchTrigger variant="icon" />
        </div>
      </Section>
    </DocsArticle>
  )
}

function Broken(): React.ReactNode {
  throw new Error('Intentional demo failure')
}
