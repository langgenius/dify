import type { ComponentProps } from 'react'

export type SliceProps<T = object> = T & {
  text: string
} & ComponentProps<'span'>
