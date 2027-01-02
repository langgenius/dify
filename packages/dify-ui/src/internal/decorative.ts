import type * as React from 'react'

/** Props of an element that is always hidden from assistive technology. */
export type DecorativeProps<Tag extends 'div' | 'span'> = Omit<
  React.ComponentProps<Tag>,
  'children' | 'role' | 'tabIndex' | keyof React.AriaAttributes
> & {
  [Key in keyof React.AriaAttributes]?: never
} & {
  role?: never
  tabIndex?: never
}

export type DecorativeSpanProps = DecorativeProps<'span'>
