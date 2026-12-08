import type * as React from 'react'
import type { ApiFunctionView, ApiPartView } from '../data/api-reference'
import type { ReleaseEntry } from '../data/releases'
import type { GeneratedBlockProps } from '../pipeline/generated-block'
import { z } from 'zod'
import { foundationBlocks } from '../pipeline/foundations/blocks'

const authoredComponents = {
  ApiReference: z.strictObject({
    module: z.string().regex(/^[a-z0-9-]+$/, 'use a @langgenius/dify-ui subpath without ./'),
  }),
  ReleaseList: z.strictObject({}),
} as const

type DemoProps = {
  preview: React.ReactNode
  children?: React.ReactNode
}

type ApiPartProps = {
  part: ApiPartView
}

type ApiFunctionProps = {
  fn: ApiFunctionView
}

type CalloutProps = {
  type: 'note' | 'tip' | 'warning' | 'danger'
  children: React.ReactNode
}

type KeyboardKeysProps = {
  combos: string[][]
}

type ApiReferenceProps = {
  module: string
  parts?: ApiPartView[]
  functions?: ApiFunctionView[]
  children?: React.ReactNode
}

type ReleaseItemProps = {
  release: ReleaseEntry
  latest?: boolean
  children?: React.ReactNode
}

type ReleaseListProps = {
  releases?: ReleaseEntry[]
  children?: React.ReactNode
}

type FoundationBlocks = typeof foundationBlocks

type FoundationComponentProps = {
  [Name in keyof FoundationBlocks]: GeneratedBlockProps<FoundationBlocks[Name]>
}

type RenderedComponentProps = FoundationComponentProps & {
  Demo: DemoProps
  ApiReference: ApiReferenceProps
  ApiPart: ApiPartProps
  ApiFunction: ApiFunctionProps
  Callout: CalloutProps
  KeyboardKeys: KeyboardKeysProps
  ReleaseList: ReleaseListProps
  ReleaseItem: ReleaseItemProps
}

export { authoredComponents, foundationBlocks }

export type { DemoProps, RenderedComponentProps }
