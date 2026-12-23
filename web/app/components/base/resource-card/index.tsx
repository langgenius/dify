'use client'

import type { ComponentProps } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useRender } from '@langgenius/dify-ui/use-render'
import { createContext, use, useId } from 'react'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { RESOURCE_CARD_GRID_CLASS_NAME } from './grid'

export function ResourceCardGrid({ className, ...props }: ComponentProps<'ul'>) {
  return (
    <ul
      // Safari list semantics: https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/list-style#accessibility
      role="list"
      className={cn('gap-2.5', RESOURCE_CARD_GRID_CLASS_NAME, className)}
      {...props}
    />
  )
}

const TitleIdContext = createContext<string | undefined>(undefined)

type ResourceCardMedia = 'icon' | 'avatar'

type ResourceCardProps = ComponentProps<'li'> & {
  /**
   * What leads the heading: a 40px icon or a 48px round avatar. Sets the card height to match.
   * @default 'icon'
   */
  media?: ResourceCardMedia
  /**
   * Hover and popup states only apply to cards people can act on.
   * @default true
   */
  interactive?: boolean
  /** Fades the content parts while the status badge and actions stay legible. */
  dimmed?: boolean
  highlighted?: boolean
}

/**
 * A workspace resource in a list, named by its `ResourceCardTitle`. Render the parts in reading
 * order, which is also the Tab order: entry, `CardStatus`, actions, tags, footer.
 *
 * The entry fills the card and the other parts sit on top of it. Only links and buttons in the tags
 * and footer take clicks; everything else there belongs to the entry.
 */
export function ResourceCard({
  media = 'icon',
  interactive = true,
  dimmed = false,
  highlighted = false,
  className,
  ...props
}: ResourceCardProps) {
  const titleId = useId()

  return (
    <TitleIdContext value={titleId}>
      <li
        aria-labelledby={titleId}
        data-media={media}
        data-dimmed={dimmed || undefined}
        className={cn(
          "group/resource-card relative isolate col-span-1 flex h-41.5 min-w-0 flex-col overflow-hidden rounded-xl bg-components-card-bg transition-shadow duration-200 ease-in-out after:pointer-events-none after:absolute after:inset-0 after:z-1 after:rounded-xl after:content-[''] has-[>[data-resource-card-entry]:focus-visible]:after:outline-2 has-[>[data-resource-card-entry]:focus-visible]:after:-outline-offset-2 has-[>[data-resource-card-entry]:focus-visible]:after:outline-state-accent-solid has-[>[data-resource-card-entry]:focus-visible]:after:outline-solid data-[media=avatar]:h-43 motion-reduce:transition-none",
          highlighted
            ? 'border-2 border-state-accent-solid shadow-[0_0_12px_4px_rgba(21,94,239,0.18)]'
            : 'border-[0.5px] border-solid border-components-card-border shadow-xs shadow-shadow-shadow-3',
          interactive &&
            'focus-within:bg-components-card-bg-alt focus-within:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)] hover:bg-components-card-bg-alt hover:shadow-md hover:shadow-shadow-shadow-5 hover:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)] has-data-popup-open:bg-components-card-bg-alt has-data-popup-open:shadow-md has-data-popup-open:shadow-shadow-shadow-5 has-data-popup-open:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)] [@media(hover:none)]:bg-components-card-bg-alt [@media(hover:none)]:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)]',
          className,
        )}
        {...props}
      />
    </TitleIdContext>
  )
}

const entryClassName =
  'flex size-full touch-manipulation flex-col rounded-xl text-start outline-hidden'

/** The card's destination. It fills the card. */
export function ResourceCardLink({ render, className, ...props }: useRender.ComponentProps<'a'>) {
  const titleId = use(TitleIdContext)

  return useRender({
    render,
    defaultTagName: 'a',
    props: {
      'aria-labelledby': titleId,
      ...props,
      'data-resource-card-entry': '',
      className: cn(entryClassName, className),
    },
  })
}

/** The card's action when it has no destination. It fills the card. */
export function ResourceCardButton({
  className,
  ...props
}: Omit<ComponentProps<'button'>, 'type'>) {
  const titleId = use(TitleIdContext)

  return (
    <button
      type="button"
      data-resource-card-entry=""
      aria-labelledby={titleId}
      className={cn(entryClassName, className)}
      {...props}
    />
  )
}

const dimmedContentClassName = 'group-data-dimmed/resource-card:opacity-30'
const overEntryClassName = 'pointer-events-none [&_:is(a,button)]:pointer-events-auto'

export function ResourceCardHeader({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      className={cn(
        'flex items-center gap-3 px-4 pt-4 pb-2 group-data-[media=avatar]/resource-card:ps-3.5 group-data-[media=avatar]/resource-card:pt-3.5',
        dimmedContentClassName,
        className,
      )}
      {...props}
    />
  )
}

export function ResourceCardHeading({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn('flex min-w-0 grow flex-col gap-0.5 py-px', className)} {...props} />
}

/** Names the card and its entry. */
export function ResourceCardTitle({
  className,
  children,
  ...props
}: Omit<ComponentProps<'h2'>, 'id'>) {
  return (
    <h2
      id={use(TitleIdContext)}
      className={cn('truncate system-md-semibold text-text-secondary', className)}
      {...props}
    >
      {children}
    </h2>
  )
}

export function ResourceCardSubtitle({ className, ...props }: ComponentProps<'p'>) {
  return <p className={cn('truncate system-xs-regular text-text-tertiary', className)} {...props} />
}

export function ResourceCardDescription({ className, ...props }: ComponentProps<'p'>) {
  return (
    <div className={cn('px-4 py-1 system-xs-regular text-text-tertiary', dimmedContentClassName)}>
      <p className={cn('line-clamp-2 min-h-8 wrap-break-word', className)} {...props} />
    </div>
  )
}

type ResourceCardActionsProps = ComponentProps<'div'> & {
  /** Keeps the actions shown while something outside the card controls the menu. */
  open?: boolean
}

export function ResourceCardActions({
  open = false,
  className,
  children,
  ...props
}: ResourceCardActionsProps) {
  return (
    <div
      className={cn(
        'pointer-events-none absolute inset-e-[-0.5px] top-[-0.5px] flex h-16 w-30 items-start justify-end bg-[linear-gradient(67deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)] p-2 opacity-0 rtl:bg-[linear-gradient(293deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)]',
        open
          ? 'opacity-100'
          : 'group-focus-within/resource-card:opacity-100 group-hover/resource-card:opacity-100 has-data-popup-open:opacity-100 [@media(hover:none)]:opacity-100',
        'group-has-data-card-status/resource-card:[@media(hover:none)]:top-5 group-has-data-card-status/resource-card:[@media(hover:none)]:h-auto',
        className,
      )}
      {...props}
    >
      <div
        className={cn(
          'flex items-center overflow-hidden rounded-[10px] border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-lg backdrop-blur-xs',
          open
            ? 'pointer-events-auto'
            : 'pointer-events-none group-focus-within/resource-card:pointer-events-auto group-hover/resource-card:pointer-events-auto has-data-popup-open:pointer-events-auto [@media(hover:none)]:pointer-events-auto',
        )}
      >
        {children}
      </div>
    </div>
  )
}

export function ResourceCardTags({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      className={cn(
        'absolute inset-x-3 bottom-9 flex h-6.5 min-w-0 items-start',
        overEntryClassName,
        dimmedContentClassName,
        className,
      )}
      {...props}
    />
  )
}

export function ResourceCardFooter({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      className={cn(
        'absolute inset-x-0 bottom-0 flex min-w-0 items-center gap-1.5 px-4 pt-2 pb-3 system-xs-regular whitespace-nowrap text-text-tertiary',
        overEntryClassName,
        dimmedContentClassName,
        className,
      )}
      {...props}
    />
  )
}

type ResourceCardStatProps = ComponentProps<'span'> & {
  icon: string
}

export function ResourceCardStat({ icon, className, children, ...props }: ResourceCardStatProps) {
  return (
    <span className={cn('flex shrink-0 items-center gap-1 system-xs-medium', className)} {...props}>
      <span aria-hidden className={cn(icon, 'size-3 text-text-quaternary')} />
      {children}
    </span>
  )
}

export function ResourceCardFooterSeparator({
  children = '·',
  className,
  ...props
}: ComponentProps<'span'>) {
  return (
    <span aria-hidden className={cn('shrink-0 text-text-quaternary', className)} {...props}>
      {children}
    </span>
  )
}

export function ResourceCardFooterText({ className, ...props }: ComponentProps<'span'>) {
  return <span className={cn('min-w-0 truncate', className)} {...props} />
}

type ResourceCardSkeletonProps = {
  /** @default 6 */
  count?: number
  /**
   * Matches cards whose heading carries a second line.
   * @default false
   */
  subtitle?: boolean
  /**
   * Matches the `media` of the loaded cards.
   * @default 'icon'
   */
  media?: ResourceCardMedia
}

export function ResourceCardSkeleton({
  count = 6,
  subtitle = false,
  media = 'icon',
}: ResourceCardSkeletonProps) {
  const avatar = media === 'avatar'

  return Array.from({ length: count }, (_, index) => (
    <div
      key={index}
      className={cn(
        'flex flex-col rounded-xl border-[0.5px] border-components-card-border bg-components-card-bg shadow-xs shadow-shadow-shadow-3',
        avatar ? 'h-43' : 'h-41.5',
      )}
    >
      <div
        className={cn('flex items-center gap-3 pe-4 pb-2', avatar ? 'ps-3.5 pt-3.5' : 'ps-4 pt-4')}
      >
        <SkeletonRectangle
          className={cn(
            'my-0 shrink-0 opacity-20',
            avatar ? 'size-12 rounded-full' : 'size-10 rounded-[10px]',
          )}
        />
        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
          <SkeletonRectangle className="my-0 h-3 w-36 max-w-full rounded-md opacity-20" />
          {subtitle && (
            <SkeletonRectangle className="my-0 h-2 w-24 max-w-full rounded-md opacity-12" />
          )}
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
        <SkeletonRectangle className="my-0 h-3 w-28 rounded-md opacity-10" />
      </div>
    </div>
  ))
}
