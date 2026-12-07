'use client'

import type { ComponentProps } from 'react'
import { cn } from '@langgenius/dify-ui/cn'

export const MAIN_CONTENT_ID = 'main-content'
const MAIN_CONTENT_HREF = `#${MAIN_CONTENT_ID}`

export function SkipLink({ className, children, ...props }: ComponentProps<'a'>) {
  return (
    <a
      href={MAIN_CONTENT_HREF}
      className={cn(
        'fixed inset-s-2 top-2 z-60 inline-flex h-9 -translate-y-[calc(100%+0.75rem)] items-center justify-center rounded-lg border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg px-3 system-sm-medium text-components-button-secondary-text outline-hidden backdrop-blur-[5px] focus-visible:translate-y-0 focus-visible:shadow-lg focus-visible:shadow-shadow-shadow-5 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        className,
      )}
      {...props}
    >
      {children}
    </a>
  )
}
