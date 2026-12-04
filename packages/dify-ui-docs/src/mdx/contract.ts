import type * as React from 'react'
import type { ApiFunctionView, ApiPartView } from '../data/api-reference'
import type { GeneratedBlockProps } from '../pipeline/generated-block'
import { z } from 'zod'
import { foundationBlocks } from '../pipeline/foundations/blocks'

const authoredComponents = {
  ApiReference: z.strictObject({
    module: z.string().regex(/^[a-z0-9-]+$/, 'use a @langgenius/dify-ui subpath without ./'),
  }),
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
}

export { authoredComponents, foundationBlocks }

export type {
  ApiFunctionProps,
  ApiPartProps,
  ApiReferenceProps,
  CalloutProps,
  DemoProps,
  FoundationComponentProps,
  KeyboardKeysProps,
  RenderedComponentProps,
}
