'use client'

import type { FileDropProps } from '@langgenius/dify-ui/file-drop'
import { cn } from '@langgenius/dify-ui/cn'
import { FileDrop } from '@langgenius/dify-ui/file-drop'

export type PageFileDropProps = FileDropProps & {
  className?: string
}

/** A `FileDrop` that fills a page region and outlines it while files are dragged over. */
export function PageFileDrop({ className, ...props }: PageFileDropProps) {
  return (
    <FileDrop
      {...props}
      className={cn(
        "relative after:pointer-events-none after:absolute after:inset-0.5 after:z-20 after:hidden after:rounded-2xl after:border-2 after:border-dashed after:border-components-dropzone-border-accent after:bg-components-dropzone-bg-accent after:content-[''] data-dragging:after:block",
        className,
      )}
    />
  )
}
