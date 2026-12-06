'use client'

import type { ComponentProps, ReactElement } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useRender } from '@langgenius/dify-ui/use-render'
import { SkeletonRectangle } from '@/app/components/base/skeleton'

type KnowledgeCardProps = ComponentProps<'li'> & {
  /** Hover and popup states only apply to cards people can act on. */
  interactive?: boolean
  /** Fades the content parts while the status badge and actions stay legible. */
  dimmed?: boolean
  highlighted?: boolean
}

export function KnowledgeCard({
  interactive = true,
  dimmed = false,
  highlighted = false,
  className,
  ...props
}: KnowledgeCardProps) {
  return (
    <li
      data-dimmed={dimmed || undefined}
      className={cn(
        "group/knowledge-card group relative isolate col-span-1 flex h-41.5 min-w-0 flex-col overflow-hidden rounded-xl bg-components-card-bg transition-shadow duration-200 ease-in-out after:pointer-events-none after:absolute after:inset-0 after:z-1 after:rounded-xl after:content-[''] has-[>[data-knowledge-card-entry]:focus-visible]:after:outline-2 has-[>[data-knowledge-card-entry]:focus-visible]:after:-outline-offset-2 has-[>[data-knowledge-card-entry]:focus-visible]:after:outline-state-accent-solid has-[>[data-knowledge-card-entry]:focus-visible]:after:outline-solid motion-reduce:transition-none",
        highlighted
          ? 'border-2 border-state-accent-solid shadow-[0_0_12px_4px_rgba(21,94,239,0.18)]'
          : 'border-[0.5px] border-solid border-components-card-border shadow-xs shadow-shadow-shadow-3',
        interactive &&
          'focus-within:bg-components-card-bg-alt focus-within:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)] hover:bg-components-card-bg-alt hover:shadow-md hover:shadow-shadow-shadow-5 hover:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)] has-data-popup-open:bg-components-card-bg-alt has-data-popup-open:shadow-md has-data-popup-open:shadow-shadow-shadow-5 has-data-popup-open:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)] [@media(hover:none)]:bg-components-card-bg-alt [@media(hover:none)]:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)]',
        className,
      )}
      {...props}
    />
  )
}

const entryClassName =
  "block rounded-t-xl text-start outline-hidden before:absolute before:inset-0 before:rounded-xl before:content-['']"

/** The card's destination. Its hit area stretches over the whole card. */
export function KnowledgeCardLink({ render, className, ...props }: useRender.ComponentProps<'a'>) {
  return useRender({
    render,
    defaultTagName: 'a',
    props: {
      ...props,
      'data-knowledge-card-entry': '',
      className: cn(entryClassName, className),
    },
  })
}

/** The card's action when it has no destination. Its hit area stretches over the whole card. */
export function KnowledgeCardButton({
  className,
  ...props
}: Omit<ComponentProps<'button'>, 'type'>) {
  return (
    <button
      type="button"
      data-knowledge-card-entry=""
      className={cn(entryClassName, 'w-full', className)}
      {...props}
    />
  )
}

const dimmedContentClassName = 'group-data-dimmed/knowledge-card:opacity-30'

export function KnowledgeCardHeader({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      className={cn('flex items-center gap-3 px-4 pt-4 pb-2', dimmedContentClassName, className)}
      {...props}
    />
  )
}

export function KnowledgeCardHeading({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn('flex min-w-0 grow flex-col gap-1 py-px', className)} {...props} />
}

export function KnowledgeCardTitle({ className, children, ...props }: ComponentProps<'h2'>) {
  return (
    // oxlint-disable-next-line dify/require-title-for-truncated-text -- Callers pass title only when no stretched entry covers the heading.
    <h2 className={cn('truncate system-md-semibold text-text-secondary', className)} {...props}>
      {children}
    </h2>
  )
}

export function KnowledgeCardDescription({ className, ...props }: ComponentProps<'p'>) {
  return (
    <div className={cn('px-4 py-1 system-xs-regular text-text-tertiary', dimmedContentClassName)}>
      {/* oxlint-disable-next-line dify/require-title-for-truncated-text -- Descriptions are unbounded user content under the stretched entry. */}
      <p className={cn('line-clamp-2 min-h-8 wrap-break-word', className)} {...props} />
    </div>
  )
}

/** Tags sit above the stretched entry so they stay their own control. */
export function KnowledgeCardTags({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      className={cn(
        'absolute inset-s-3 inset-e-3 top-26 flex h-6.5 min-w-0 items-start',
        dimmedContentClassName,
        className,
      )}
      {...props}
    />
  )
}

export function KnowledgeCardFooter({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      className={cn(
        'mt-auto flex min-w-0 items-center gap-3 px-4 pt-2 pb-3 system-xs-regular whitespace-nowrap text-text-tertiary',
        dimmedContentClassName,
        'group-data-dimmed/knowledge-card:pointer-events-none group-data-dimmed/knowledge-card:[&_button]:pointer-events-auto',
        className,
      )}
      {...props}
    />
  )
}

type KnowledgeCardStatProps = ComponentProps<'span'> & {
  icon: string
}

export function KnowledgeCardStat({ icon, className, children, ...props }: KnowledgeCardStatProps) {
  return (
    <span className={cn('flex shrink-0 items-center gap-1 system-xs-medium', className)} {...props}>
      <span aria-hidden className={cn(icon, 'size-3 text-text-quaternary')} />
      {children}
    </span>
  )
}

export function KnowledgeCardFooterSeparator() {
  return (
    <span aria-hidden className="shrink-0 text-divider-deep">
      /
    </span>
  )
}

export function KnowledgeCardFooterText({ className, ...props }: ComponentProps<'span'>) {
  return (
    // oxlint-disable-next-line dify/require-title-for-truncated-text -- The stretched entry covers the footer text, which is supplemental.
    <span className={cn('min-w-0 truncate', className)} {...props} />
  )
}

type KnowledgeCardActionsProps = ComponentProps<'div'> & {
  /** Keeps the actions shown while something outside the card controls the menu. */
  open?: boolean
}

export function KnowledgeCardActions({
  open = false,
  className,
  children,
  ...props
}: KnowledgeCardActionsProps) {
  return (
    <div
      className={cn(
        'pointer-events-none absolute inset-e-[-0.5px] top-[-0.5px] flex h-16 w-30 items-start justify-end bg-[linear-gradient(67deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)] p-2 opacity-0 rtl:bg-[linear-gradient(293deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)]',
        open
          ? 'opacity-100'
          : 'group-focus-within:opacity-100 group-hover:opacity-100 has-data-popup-open:opacity-100 [@media(hover:none)]:opacity-100',
        className,
      )}
      {...props}
    >
      <div
        className={cn(
          'flex items-center overflow-hidden rounded-[10px] border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-lg backdrop-blur-xs',
          open
            ? 'pointer-events-auto'
            : 'pointer-events-none group-focus-within:pointer-events-auto group-hover:pointer-events-auto has-data-popup-open:pointer-events-auto [@media(hover:none)]:pointer-events-auto',
        )}
      >
        {children}
      </div>
    </div>
  )
}

const statusToneClassNames = {
  neutral: 'bg-background-section-burn text-text-tertiary',
  accent: 'bg-util-colors-indigo-indigo-200 text-util-colors-indigo-indigo-700',
  destructive: 'bg-util-colors-red-red-100 text-util-colors-red-red-600',
} as const

type KnowledgeCardStatusProps = ComponentProps<'div'> & {
  tone?: keyof typeof statusToneClassNames
  icon?: ReactElement
}

/** Corner badge for the card status. Give it an id and point the entry's description at it. */
export function KnowledgeCardStatus({
  tone = 'neutral',
  icon,
  children,
  className,
  ...props
}: KnowledgeCardStatusProps) {
  const toneClassName = statusToneClassNames[tone]
  return (
    <div className="pointer-events-none absolute inset-e-0 top-[-0.5px] flex h-5 items-start overflow-hidden">
      <div
        className={cn(
          'h-5 w-3 [clip-path:polygon(0_0,100%_0,100%_100%)] rtl:-scale-x-100',
          toneClassName,
        )}
      />
      <div
        className={cn(
          'flex h-5 items-center gap-0.5 ps-0.5 pe-2 system-2xs-medium-uppercase',
          toneClassName,
          className,
        )}
        {...props}
      >
        {icon}
        {children}
      </div>
    </div>
  )
}

type KnowledgeCardSkeletonProps = {
  count?: number
  /** Matches cards whose heading carries a second metadata line. */
  meta?: boolean
}

export function KnowledgeCardSkeleton({ count = 6, meta = false }: KnowledgeCardSkeletonProps) {
  return Array.from({ length: count }, (_, index) => (
    <div
      key={index}
      className="flex h-41.5 flex-col rounded-xl border-[0.5px] border-components-card-border bg-components-card-bg shadow-xs shadow-shadow-shadow-3"
    >
      <div className="flex items-center gap-3 px-4 pt-4 pb-2">
        <SkeletonRectangle className="my-0 size-10 shrink-0 rounded-[10px] opacity-20" />
        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
          <SkeletonRectangle className="my-0 h-3 w-36 max-w-full rounded-md opacity-20" />
          {meta && <SkeletonRectangle className="my-0 h-2 w-24 max-w-full rounded-md opacity-12" />}
        </div>
      </div>
      <div className="flex min-h-10 flex-col gap-2 px-4 py-2">
        <SkeletonRectangle className="my-0 h-2 w-full rounded-md opacity-12" />
        <SkeletonRectangle className="my-0 h-2 w-3/4 rounded-md opacity-10" />
      </div>
      <div className="flex h-6.5 items-start px-4">
        <SkeletonRectangle className="my-0 h-5 w-16 rounded-md opacity-12" />
      </div>
      <div className="mt-auto flex items-center gap-3 px-4 pt-2 pb-3">
        <SkeletonRectangle className="my-0 h-3 w-8 rounded-md opacity-12" />
        <SkeletonRectangle className="my-0 h-3 w-8 rounded-md opacity-12" />
        <SkeletonRectangle className="my-0 h-3 w-28 rounded-md opacity-10" />
      </div>
    </div>
  ))
}
