'use client'

import type { ComponentProps, Dispatch, ReactElement, SetStateAction } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useRender } from '@langgenius/dify-ui/use-render'
import { createContext, use, useId, useLayoutEffect, useMemo, useState } from 'react'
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

type SetRegisteredId = Dispatch<SetStateAction<string | undefined>>

type ResourceCardContextValue = {
  titleId: string
  statusId: string | undefined
  descriptionId: string | undefined
  setStatusId: SetRegisteredId
  setDescriptionId: SetRegisteredId
}

const ResourceCardContext = createContext<ResourceCardContextValue | undefined>(undefined)

function useResourceCardContext() {
  const context = use(ResourceCardContext)
  if (!context) throw new Error('ResourceCard parts must be rendered inside ResourceCard.')
  return context
}

function useRegisteredId(setId: SetRegisteredId, enabled = true) {
  const id = useId()

  useLayoutEffect(() => {
    if (!enabled) return
    setId(id)
    return () => setId((currentId) => (currentId === id ? undefined : currentId))
  }, [enabled, id, setId])

  return id
}

type NamedByTitle = {
  'aria-label'?: never
  'aria-labelledby'?: never
}

const mediaClassNames = {
  icon: 'h-41.5 [--resource-card-media-inset:--spacing(4)]',
  avatar: 'h-43 [--resource-card-media-inset:--spacing(3.5)]',
} as const

type ResourceCardMedia = keyof typeof mediaClassNames

type ResourceCardProps = Omit<ComponentProps<'li'>, keyof NamedByTitle> &
  NamedByTitle & {
    /**
     * What leads the heading: a 40px icon or a 48px round avatar. Sets the card height to match.
     * @default 'icon'
     */
    media?: ResourceCardMedia
    /**
     * Hover and popup states only apply to cards people can act on, which includes every card with
     * `ResourceCardActions`.
     * @default true
     */
    interactive?: boolean
    /**
     * Fades the content parts while the status badge and actions stay legible.
     * @default false
     */
    dimmed?: boolean
    /**
     * Points out a card that just appeared or changed.
     * @default false
     */
    highlighted?: boolean
  }

/**
 * A workspace resource in a list. Render the parts in reading order, which is also the Tab order:
 * entry, status, actions, tags, footer.
 *
 * `ResourceCardTitle` names the card and its entry. The status, then the description, describe the
 * entry. The entry fills the card and the other parts sit on top of it. Only links and buttons in
 * the tags and footer take clicks; everything else there belongs to the entry.
 *
 * Props cover only what several cards share. Build a card's own structure from the parts it needs
 * and their children, and change a part's size or spacing through its `className`.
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
  const [statusId, setStatusId] = useState<string>()
  const [descriptionId, setDescriptionId] = useState<string>()
  const context = useMemo(
    () => ({ titleId, statusId, descriptionId, setStatusId, setDescriptionId }),
    [titleId, statusId, descriptionId],
  )

  return (
    <ResourceCardContext value={context}>
      <li
        aria-labelledby={titleId}
        data-dimmed={dimmed || undefined}
        className={cn(
          "group/resource-card relative isolate col-span-1 flex min-w-0 flex-col overflow-hidden rounded-xl bg-components-card-bg transition-shadow duration-200 ease-in-out after:pointer-events-none after:absolute after:inset-0 after:z-1 after:rounded-xl after:content-[''] has-[>[data-resource-card-entry]:focus-visible]:after:outline-2 has-[>[data-resource-card-entry]:focus-visible]:after:-outline-offset-2 has-[>[data-resource-card-entry]:focus-visible]:after:outline-state-accent-solid has-[>[data-resource-card-entry]:focus-visible]:after:outline-solid motion-reduce:transition-none",
          mediaClassNames[media],
          highlighted
            ? 'border-2 border-state-accent-solid shadow-[0_0_12px_4px_rgba(21,94,239,0.18)]'
            : 'border-[0.5px] border-solid border-components-card-border shadow-xs shadow-shadow-shadow-3',
          interactive &&
            'focus-within:bg-components-card-bg-alt focus-within:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)] hover:bg-components-card-bg-alt hover:shadow-md hover:shadow-shadow-shadow-5 hover:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)] has-data-popup-open:bg-components-card-bg-alt has-data-popup-open:shadow-md has-data-popup-open:shadow-shadow-shadow-5 has-data-popup-open:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)] [@media(hover:none)]:bg-components-card-bg-alt [@media(hover:none)]:[--color-tag-selector-mask-bg:var(--color-tag-selector-mask-hover-bg)]',
          className,
        )}
        {...props}
      />
    </ResourceCardContext>
  )
}

function useEntryProps(describedBy: string | undefined) {
  const { titleId, statusId, descriptionId } = useResourceCardContext()

  return {
    'data-resource-card-entry': '',
    'aria-labelledby': titleId,
    'aria-describedby':
      [statusId, descriptionId, describedBy].filter(Boolean).join(' ') || undefined,
  }
}

type ResourceCardLinkProps = Omit<useRender.ComponentProps<'a'>, keyof NamedByTitle> & NamedByTitle

/** The card's destination. `aria-describedby` adds to the status and description. */
export function ResourceCardLink({
  render,
  className,
  'aria-describedby': describedBy,
  ...props
}: ResourceCardLinkProps) {
  const entryProps = useEntryProps(describedBy)

  return useRender({
    render,
    defaultTagName: 'a',
    props: {
      ...props,
      ...entryProps,
      className: cn(
        'flex size-full touch-manipulation flex-col rounded-xl text-start outline-hidden',
        className,
      ),
    },
  })
}

type ResourceCardButtonProps = Omit<ComponentProps<'button'>, 'type' | keyof NamedByTitle> &
  NamedByTitle

/** The card's action when it has no destination. `aria-describedby` adds to the status and description. */
export function ResourceCardButton({
  className,
  'aria-describedby': describedBy,
  ...props
}: ResourceCardButtonProps) {
  const entryProps = useEntryProps(describedBy)

  return (
    <button
      type="button"
      {...props}
      {...entryProps}
      className={cn(
        'flex size-full touch-manipulation flex-col rounded-xl text-start outline-hidden',
        className,
      )}
    />
  )
}

export function ResourceCardHeader({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      className={cn(
        'flex items-center gap-3 ps-(--resource-card-media-inset) pe-4 pt-(--resource-card-media-inset) pb-2 group-data-dimmed/resource-card:opacity-30',
        className,
      )}
      {...props}
    />
  )
}

export function ResourceCardHeading({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn('flex min-w-0 grow flex-col gap-0.5 py-px', className)} {...props} />
}

/** Renders an `<h2>`. Use `render` to pick the level that fits the page outline. */
export function ResourceCardTitle({
  render,
  className,
  ...props
}: Omit<useRender.ComponentProps<'h2'>, 'id'>) {
  const { titleId } = useResourceCardContext()

  return useRender({
    render,
    defaultTagName: 'h2',
    props: {
      ...props,
      id: titleId,
      className: cn('truncate system-md-semibold text-text-secondary', className),
    },
  })
}

export function ResourceCardSubtitle({ className, ...props }: ComponentProps<'p'>) {
  return <p className={cn('truncate system-xs-regular text-text-tertiary', className)} {...props} />
}

export function ResourceCardDescription({
  className,
  children,
  ...props
}: Omit<ComponentProps<'div'>, 'id'>) {
  const { setDescriptionId } = useResourceCardContext()
  const id = useRegisteredId(setDescriptionId, Boolean(children))

  return (
    <div
      className={cn(
        'px-4 py-1 system-xs-regular text-text-tertiary group-data-dimmed/resource-card:opacity-30',
        className,
      )}
      {...props}
    >
      <p id={id} className="line-clamp-2 min-h-8 wrap-break-word">
        {children}
      </p>
    </div>
  )
}

const statusToneClassNames = {
  neutral: 'text-text-tertiary before:bg-background-section-burn',
  accent: 'text-util-colors-indigo-indigo-700 before:bg-util-colors-indigo-indigo-200',
  destructive: 'text-util-colors-red-red-600 before:bg-util-colors-red-red-100',
} as const

type ResourceCardStatusProps = Omit<ComponentProps<'div'>, 'id'> & {
  /** @default 'neutral' */
  tone?: keyof typeof statusToneClassNames
  icon?: ReactElement
}

/** Corner badge for a state people should notice before opening the card. */
export function ResourceCardStatus({
  tone = 'neutral',
  icon,
  children,
  className,
  ...props
}: ResourceCardStatusProps) {
  const id = useRegisteredId(useResourceCardContext().setStatusId)

  return (
    <div
      id={id}
      data-resource-card-status=""
      className={cn(
        "pointer-events-none absolute inset-e-0 top-[-0.5px] isolate flex h-5 items-center gap-0.5 ps-3.25 pe-2 system-2xs-medium-uppercase before:absolute before:inset-0 before:-z-1 before:content-[''] before:[clip-path:polygon(0_0,100%_0,100%_100%,0.8125rem_100%,0.703rem_1.2375rem,0.6rem_1.2rem,0.51rem_1.1375rem,0.4375rem_1.056rem,0.384rem_0.96rem)] rtl:before:-scale-x-100",
        statusToneClassNames[tone],
        className,
      )}
      {...props}
    >
      {icon}
      {children}
    </div>
  )
}

type ResourceCardActionsProps = ComponentProps<'div'> & {
  /**
   * Keeps the actions shown while their menu is opened from elsewhere or an action is running.
   * @default false
   */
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
        'group-has-data-resource-card-status/resource-card:[@media(hover:none)]:top-5 group-has-data-resource-card-status/resource-card:[@media(hover:none)]:h-auto',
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
        'pointer-events-none absolute inset-x-3 bottom-9 flex h-6.5 min-w-0 items-start group-data-dimmed/resource-card:opacity-30 group-data-dimmed/resource-card:has-focus-visible:opacity-100 [&_:is(a,button)]:pointer-events-auto',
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
        'pointer-events-none absolute inset-x-0 bottom-0 flex min-w-0 items-center gap-1.5 px-4 pt-2 pb-3 system-xs-regular whitespace-nowrap text-text-tertiary group-data-dimmed/resource-card:opacity-30 group-data-dimmed/resource-card:has-focus-visible:opacity-100 [&_:is(a,button)]:pointer-events-auto',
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

/** Placeholder for cards with a header, description, tags and footer. */
export function ResourceCardSkeleton({
  count = 6,
  subtitle = false,
  media = 'icon',
}: ResourceCardSkeletonProps) {
  return Array.from({ length: count }, (_, index) => (
    <div
      key={index}
      className={cn(
        'flex flex-col rounded-xl border-[0.5px] border-components-card-border bg-components-card-bg shadow-xs shadow-shadow-shadow-3',
        mediaClassNames[media],
      )}
    >
      <ResourceCardHeader>
        <SkeletonRectangle
          className={cn(
            'my-0 shrink-0 opacity-20',
            media === 'avatar' ? 'size-12 rounded-full' : 'size-10 rounded-[10px]',
          )}
        />
        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
          <SkeletonRectangle className="my-0 h-3 w-36 max-w-full rounded-md opacity-20" />
          {subtitle && (
            <SkeletonRectangle className="my-0 h-2 w-24 max-w-full rounded-md opacity-12" />
          )}
        </div>
      </ResourceCardHeader>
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
