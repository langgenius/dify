import type { NavigationEntry } from '../site/navigation'
import { cn } from '@langgenius/dify-ui/cn'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { Link, useLocation } from '@tanstack/react-router'
import * as React from 'react'
import { insetFocusRingClassName } from './focus'
import { isModifiedClick, scrollToTop } from './link-click'

function revealCurrent(viewport: HTMLElement | null, selector: string) {
  const item = viewport?.querySelector<HTMLElement>(selector)
  if (!viewport || !item) return
  const scrollFadeMargin =
    Number.parseFloat(getComputedStyle(viewport).scrollPaddingBlockStart) || 0
  const top = item.offsetTop
  const bottom = top + item.offsetHeight
  const topEdge = viewport.scrollTop > 0 ? viewport.scrollTop + scrollFadeMargin : 0
  const bottomEdge =
    viewport.scrollTop + viewport.clientHeight < viewport.scrollHeight - 1
      ? viewport.scrollTop + viewport.clientHeight - scrollFadeMargin
      : viewport.scrollTop + viewport.clientHeight
  if (top >= topEdge && bottom <= bottomEdge) return
  viewport.scrollTop = Math.max(0, top - viewport.clientHeight / 3)
}

type SideNavProps = Omit<React.ComponentProps<'nav'>, 'aria-label'> & {
  'aria-label': string
  footer?: React.ReactNode
}

function SideNav({ className, footer, children, ...props }: SideNavProps) {
  const viewportRef = React.useRef<HTMLDivElement>(null)
  const pathname = useLocation({ select: (location) => location.pathname })

  React.useEffect(() => {
    revealCurrent(viewportRef.current, `a[href="${CSS.escape(pathname)}"]`)
  }, [pathname])

  return (
    <nav className={cn('flex min-h-0 flex-col', className)} {...props}>
      <ScrollArea className="min-h-0 flex-1">
        <ScrollAreaViewport
          ref={viewportRef}
          className="docs-scroll-fade relative data-has-overflow-y:overscroll-y-contain"
        >
          <ScrollAreaContent style={{ minWidth: 0 }} className="ps-3 pe-7 pt-6 pb-10">
            {children}
          </ScrollAreaContent>
        </ScrollAreaViewport>
        <ScrollAreaScrollbar orientation="vertical" className="me-1 py-2">
          <ScrollAreaThumb />
        </ScrollAreaScrollbar>
      </ScrollArea>
      {footer}
    </nav>
  )
}

const SideNavLabelIdContext = React.createContext<string | undefined>(undefined)

function SideNavSection({ className, children, ...props }: React.ComponentProps<'div'>) {
  const labelId = React.useId()
  return (
    <SideNavLabelIdContext value={labelId}>
      <div className={cn('group/section', className)} {...props}>
        {children}
      </div>
    </SideNavLabelIdContext>
  )
}

function SideNavLabel({ className, ...props }: React.ComponentProps<'div'>) {
  const id = React.use(SideNavLabelIdContext)
  return (
    <div
      id={id}
      className={cn(
        'docs-label px-3 pt-6 pb-1.5 text-text-tertiary group-first/section:pt-0',
        className,
      )}
      {...props}
    />
  )
}

function SideNavList({ className, ...props }: React.ComponentProps<'ul'>) {
  const labelId = React.use(SideNavLabelIdContext)
  return <ul aria-labelledby={labelId} className={cn('flex flex-col', className)} {...props} />
}

type SideNavItemProps = {
  section: NavigationEntry['section']
  slug: string
  current: boolean
  onClick?: (event: React.MouseEvent<HTMLAnchorElement>) => void
  children: React.ReactNode
}

function SideNavItem({ section, slug, current, onClick, children }: SideNavItemProps) {
  return (
    <li>
      <Link
        to="/$section/$slug"
        params={{ section, slug }}
        aria-current={current ? 'page' : undefined}
        onClick={(event) => {
          onClick?.(event)
          if (!current || event.defaultPrevented || isModifiedClick(event)) return
          event.preventDefault()
          scrollToTop()
        }}
        className={cn(
          'docs-small relative flex min-h-8 items-center rounded-lg px-3 py-1 text-text-secondary not-aria-[current=page]:hover:bg-state-base-hover not-aria-[current=page]:hover:text-text-primary active:bg-state-base-active',
          'aria-[current=page]:bg-state-accent-active aria-[current=page]:font-medium aria-[current=page]:text-text-accent',
          'forced-colors:aria-[current=page]:before:absolute forced-colors:aria-[current=page]:before:inset-y-1.5 forced-colors:aria-[current=page]:before:start-0 forced-colors:aria-[current=page]:before:border-s-2 forced-colors:aria-[current=page]:before:border-[Highlight]',
          insetFocusRingClassName,
        )}
      >
        {children}
      </Link>
    </li>
  )
}

export { revealCurrent, SideNav, SideNavItem, SideNavLabel, SideNavList, SideNavSection }
