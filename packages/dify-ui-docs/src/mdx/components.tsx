import type { MDXComponents } from 'mdx/types'
import type * as React from 'react'
import type { RenderedComponentProps } from './contract'
import { ApiPart } from '../ui/api-part'
import { ApiReference } from '../ui/api-reference'
import { CodeBlock } from '../ui/code-block'
import { Demo } from '../ui/demo'

type RenderedComponents = {
  [Name in keyof RenderedComponentProps]: React.ComponentType<RenderedComponentProps[Name]>
}

const docsComponents = {
  ApiPart,
  ApiReference,
  Demo,
  pre: CodeBlock,
} satisfies RenderedComponents & MDXComponents

export { docsComponents }
