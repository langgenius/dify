import type * as React from 'react'
import type { ApiPart } from '../data/api-reference'
import { z } from 'zod'

const authoredComponents = {
  Demo: z.strictObject({
    src: z.string().regex(/^\.\/demos\/[a-z0-9-]+\.tsx$/, 'use ./demos/<kebab-case>.tsx'),
  }),
  ApiReference: z.strictObject({
    module: z.string().regex(/^[a-z0-9-]+$/, 'use a @langgenius/dify-ui subpath without ./'),
  }),
} as const

type DemoProps = {
  src: string
  component: React.ComponentType
  children: React.ReactNode
}

type ApiPartProps = {
  part: ApiPart
}

type ApiReferenceProps = {
  module: string
  children: React.ReactNode
}

type RenderedComponentProps = {
  Demo: DemoProps
  ApiReference: ApiReferenceProps
  ApiPart: ApiPartProps
}

export { authoredComponents }

export type { ApiPartProps, ApiReferenceProps, DemoProps, RenderedComponentProps }
