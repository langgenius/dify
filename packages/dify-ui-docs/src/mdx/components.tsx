import type { MDXComponents } from 'mdx/types'
import type { DemoSourceFile } from '../ui/demo'
import type { DemoProps, RenderedComponentProps } from './contract'
import { asMarkdown } from 'fumadocs-core/server'
import * as React from 'react'
import { ApiFunction, ApiPart, ApiReference } from '../ui/api-reference'
import { Callout } from '../ui/callout'
import { CodeBlock, InsidePreContext } from '../ui/code-block'
import { Demo, DemoPreview, DemoSource } from '../ui/demo'
import { foundationComponents } from '../ui/foundations'
import { HeadingAnchor } from '../ui/heading'
import { InlineCode } from '../ui/inline-code'
import { KeyboardKeys } from '../ui/keys'
import { TextLink } from '../ui/link'
import { ReleaseItem, ReleaseList } from '../ui/releases'
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRow } from '../ui/table'

type RenderedComponents = {
  [Name in keyof RenderedComponentProps]: React.ComponentType<RenderedComponentProps[Name]>
}

function MdxCode(props: React.ComponentProps<'code'>) {
  const insidePre = React.use(InsidePreContext)
  if (insidePre) return <code {...props} />
  return <InlineCode {...props} />
}

type DemoCodeElementProps = {
  children?: React.ReactNode
  title?: string
  'data-lines'?: number | string
}

function collectDemoCodeElements(
  node: React.ReactNode,
): React.ReactElement<DemoCodeElementProps>[] {
  if (Array.isArray(node)) return node.flatMap(collectDemoCodeElements)
  if (!React.isValidElement<DemoCodeElementProps>(node)) return []
  if (node.type === React.Fragment) return collectDemoCodeElements(node.props.children)
  return [node]
}

function extractDemoFiles(children: React.ReactNode): DemoSourceFile[] {
  return collectDemoCodeElements(children).map((element) => {
    const rawLines = element.props['data-lines']
    const lines = typeof rawLines === 'number' ? rawLines : Number(rawLines ?? 0)
    return {
      name: element.props.title ?? 'demo.tsx',
      lines: Number.isFinite(lines) ? lines : 0,
      code: element,
    }
  })
}

function MdxDemo({ preview, children }: DemoProps) {
  const target = asMarkdown()
  if (target === 'search') return null
  if (target === 'markdown') return typeof children === 'string' ? children.trim() : children
  return (
    <Demo>
      <DemoPreview>{preview}</DemoPreview>
      <DemoSource files={extractDemoFiles(children)} />
    </Demo>
  )
}

const docsComponents = {
  ApiFunction,
  ApiPart,
  ApiReference,
  Callout,
  Demo: MdxDemo,
  KeyboardKeys,
  ReleaseItem,
  ReleaseList,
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
