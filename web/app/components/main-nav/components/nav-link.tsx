'use client'

import type { ComponentProps, PointerEvent, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { useLocale } from '#i18n'
import { useStudioListHref } from '@/app/components/apps/list-navigation-state'
import Link from '@/next/link'
import { prefetchStaticRouteQueries, shouldPrefetchFullStaticRoute } from '../route-prefetch'

const HOVER_PREFETCH_DELAY_MS = 50

export type MainNavItem = {
  href: string
  label: string
  active: (pathname: string) => boolean
  icon: string
  activeIcon: string
}

const NavIcon = ({ icon, className }: { icon: string; className?: string }) => (
  <span aria-hidden className={cn(icon, 'h-5 w-5 shrink-0', className)} />
)

type MainNavLinkProps = Pick<ComponentProps<'a'>, 'target' | 'rel'> & {
  item: MainNavItem
  pathname: string
  children?: ReactNode
}

const NavLink = ({
  item,
  pathname,
  children,
  href,
  target,
  rel,
}: MainNavLinkProps & { href: string }) => {
  const queryClient = useQueryClient()
  const locale = useLocale()
  const hoverTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const activated = item.active(pathname)
  const isExternal = target === '_blank'
  // New-window links must preserve the Webapp URL without Console's base path.
  const LinkComponent = isExternal ? 'a' : Link

  const clearHoverPrefetch = () => {
    if (hoverTimerRef.current !== null) {
      clearTimeout(hoverTimerRef.current)
      hoverTimerRef.current = null
    }
  }

  useEffect(() => clearHoverPrefetch, [])

  const triggerIntentPrefetch = () => {
    clearHoverPrefetch()
    if (isExternal) return
    prefetchStaticRouteQueries(queryClient, href, { currentPathname: pathname, locale })
  }

  const handlePointerDown = (event: PointerEvent<HTMLAnchorElement>) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
      return
    triggerIntentPrefetch()
  }

  const scheduleHoverPrefetch = () => {
    if (isExternal) return
    clearHoverPrefetch()
    hoverTimerRef.current = setTimeout(() => {
      hoverTimerRef.current = null
      prefetchStaticRouteQueries(queryClient, href, { currentPathname: pathname, locale })
    }, HOVER_PREFETCH_DELAY_MS)
  }

  const linkProps = isExternal
    ? {}
    : {
        scroll: false,
        ...(shouldPrefetchFullStaticRoute(href) ? { prefetch: true } : {}),
        onPointerDown: handlePointerDown,
        onFocus: triggerIntentPrefetch,
        onMouseEnter: scheduleHoverPrefetch,
        onMouseLeave: clearHoverPrefetch,
      }

  return (
    <LinkComponent
      href={href}
      target={target}
      rel={rel}
      {...linkProps}
      aria-current={activated ? 'page' : undefined}
      title={item.label}
      className={cn(
        'group relative flex h-8 w-full items-center gap-2 rounded-[10px] px-2 py-1.5 outline-hidden transition-colors focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        'not-aria-[current=page]:bg-components-main-nav-nav-button-bg not-aria-[current=page]:system-md-medium not-aria-[current=page]:text-components-main-nav-nav-button-text not-aria-[current=page]:hover:bg-components-main-nav-nav-button-bg-hover not-aria-[current=page]:hover:text-components-main-nav-nav-button-text',
        'aria-[current=page]:dify-blue-glass-surface aria-[current=page]:z-1',
      )}
    >
      <NavIcon icon={item.icon} className="group-aria-[current=page]:hidden" />
      <NavIcon icon={item.activeIcon} className="hidden group-aria-[current=page]:block" />
      <span className="min-w-0 truncate group-aria-[current=page]:text-shadow-[0px_0px_8px_var(--color-components-main-nav-glass-text-glow)]">
        {item.label}
      </span>
      {children}
    </LinkComponent>
  )
}

const StudioNavLink = (props: MainNavLinkProps) => {
  const href = useStudioListHref('/apps')

  return <NavLink {...props} href={href} />
}

const MainNavLink = (props: MainNavLinkProps) =>
  props.item.href === '/apps' ? (
    <StudioNavLink {...props} />
  ) : (
    <NavLink {...props} href={props.item.href} />
  )

export default MainNavLink
