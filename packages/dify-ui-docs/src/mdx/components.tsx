import type { MDXComponents } from 'mdx/types'
import type { DemoProps, RenderedComponentProps } from './contract'
import { asMarkdown } from 'fumadocs-core/server'
import * as React from 'react'
import { ApiPart, ApiReference } from '../ui/api-reference'
import { Callout } from '../ui/callout'
import { CodeBlock, InsidePreContext } from '../ui/code-block'
import { Demo, DemoPreview, DemoSource } from '../ui/demo'
import { foundationComponents } from '../ui/foundations'
import { HeadingAnchor } from '../ui/heading'
import { InlineCode } from '../ui/inline-code'
import { KeyboardKeys } from '../ui/keys'
import { TextLink } from '../ui/link'
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRow } from '../ui/table'

type RenderedComponents = {
  [Name in keyof RenderedComponentProps]: React.ComponentType<RenderedComponentProps[Name]>
}

function MdxCode(props: React.ComponentProps<'code'>) {
  const insidePre = React.use(InsidePreContext)
  if (insidePre) return <code {...props} />
  return <InlineCode {...props} />
}

function MdxDemo({ component: Example, file, source, children }: DemoProps) {
  const target = asMarkdown()
  if (target === 'search') return null
  if (target === 'markdown') return `\`\`\`tsx title="${file.name}"\n${source}\n\`\`\``
  return (
    <Demo>
      <DemoPreview>
        <Example />
      </DemoPreview>
      <DemoSource files={[{ name: file.name, lines: file.lines, code: children }]} />
    </Demo>
  )
}

const docsComponents = {
  ApiPart,
  ApiReference,
  Callout,
  Demo: MdxDemo,
  KeyboardKeys,
  ...foundationComponents,
  a: TextLink,
  code: MdxCode,
  h2: (props: React.ComponentProps<'h2'>) => <HeadingAnchor as="h2" {...props} />,
  h3: (props: React.ComponentProps<'h3'>) => <HeadingAnchor as="h3" {...props} />,
  h4: (props: React.ComponentProps<'h4'>) => <HeadingAnchor as="h4" {...props} />,
  pre: CodeBlock,
  table: Table,
  thead: TableHead,
  tbody: TableBody,
  tr: TableRow,
  th: (props: React.ComponentProps<'th'>) => <TableHeaderCell {...props} scope="col" />,
  td: TableCell,
} satisfies RenderedComponents & MDXComponents

export { docsComponents }
