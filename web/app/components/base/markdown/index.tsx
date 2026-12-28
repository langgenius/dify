import type { ComponentType, ReactNode } from 'react'
import type { SimplePluginInfo, StreamdownWrapperProps } from './streamdown-wrapper'
import { cn } from '@langgenius/dify-ui/cn'
import { noop } from '@tanstack/react-query'
import flow from 'es-toolkit/compat/flow'
import { lazy, memo, Suspense, useEffect, useMemo, useState } from 'react'
import { useLocale } from '#i18n'
import { preprocessLaTeX, preprocessThinkTag } from './markdown-utils'

let loadedStreamdownWrapper: ComponentType<StreamdownWrapperProps> | undefined

const loadStreamdownWrapper = async () => {
  const module = await import('./streamdown-wrapper')
  loadedStreamdownWrapper = module.default
  return module
}

const LazyStreamdownWrapper = lazy(loadStreamdownWrapper)

const preprocess = flow([preprocessThinkTag, preprocessLaTeX])

const EMPTY_COMPONENTS = {} as const
const MARKDOWN_DIVIDER_ONLY_RE =
  /^(?:[ \t]*\r?\n)*[ \t]{0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})(?:\r?\n[ \t]*)*$/

/**
 * @fileoverview Main Markdown rendering component.
 * This file was refactored to extract individual block renderers and utility functions
 * into separate modules for better organization and maintainability as of [Date of refactor].
 * Further refactoring candidates (custom block components not fitting general categories)
 * are noted in their respective files if applicable.
 */
export type MarkdownProps = {
  content: string
  className?: string
  pluginInfo?: SimplePluginInfo
} & Pick<
  StreamdownWrapperProps,
  | 'customComponents'
  | 'customDisallowedElements'
  | 'remarkPlugins'
  | 'rehypePlugins'
  | 'isAnimating'
  | 'mode'
  | 'renderSoftBreaks'
>

export const Markdown = memo((props: MarkdownProps) => {
  const locale = useLocale()
  const {
    content,
    customComponents = EMPTY_COMPONENTS,
    pluginInfo,
    isAnimating,
    customDisallowedElements,
    remarkPlugins,
    rehypePlugins,
    mode,
    className,
    renderSoftBreaks,
  } = props
  const [StreamdownWrapper] = useState(() => loadedStreamdownWrapper ?? LazyStreamdownWrapper)
  const latexContent = useMemo(() => preprocess(content), [content])
  const hasContent = !!latexContent.trim() && !MARKDOWN_DIVIDER_ONLY_RE.test(latexContent)

  return (
    <div
      dir={locale === 'fa-IR' || locale === 'ar-TN' ? 'rtl' : undefined}
      className={cn('markdown-body', 'text-text-primary!', className)}
      data-testid="markdown-body"
    >
      {hasContent && (
        <Suspense fallback={null}>
          <StreamdownWrapper
            pluginInfo={pluginInfo}
            latexContent={latexContent}
            customComponents={customComponents}
            customDisallowedElements={customDisallowedElements}
            remarkPlugins={remarkPlugins}
            rehypePlugins={rehypePlugins}
            isAnimating={isAnimating}
            mode={mode}
            renderSoftBreaks={renderSoftBreaks}
          />
        </Suspense>
      )}
    </div>
  )
})

Markdown.displayName = 'Markdown'

type MarkdownSkeletonProps = {
  children: ReactNode
  className?: string
}

/** Gives skeleton lines the line height of Markdown text, and loads its renderer in the meantime. */
export function MarkdownSkeleton({ children, className }: MarkdownSkeletonProps) {
  useEffect(() => {
    loadStreamdownWrapper().catch(noop)
  }, [])

  return <div className={cn('markdown-body', className)}>{children}</div>
}
