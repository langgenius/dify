import type { ComponentProps, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { useLocale } from '#i18n'
import { useStudioListHref } from '@/app/components/apps/list-navigation-state'
import { usePrefetchOnIntent } from '@/hooks/use-prefetch-on-intent'
import { getLinkQueries } from '../route-prefetch'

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
  const activated = item.active(pathname)
  const isExternal = target === '_blank'
  const prefetchHandlers = usePrefetchOnIntent({
    href,
    enabled: !isExternal && href.split('?')[0] !== pathname,
    prefetchOnPointerDown: true,
    getQueries: () => getLinkQueries(href, { queryClient, locale }),
  })

  const linkProps = {
    target,
    rel,
    'aria-current': activated ? ('page' as const) : undefined,
    title: item.label,
    className: cn(
      'group relative flex h-8 w-full items-center gap-2 rounded-[10px] px-2 py-1.5 outline-hidden -outline-offset-2 outline-state-accent-solid transition-colors focus-visible:outline-2 focus-visible:outline-solid',
      'not-aria-[current=page]:bg-components-main-nav-nav-button-bg not-aria-[current=page]:system-md-medium not-aria-[current=page]:text-components-main-nav-nav-button-text not-aria-[current=page]:hover:bg-components-main-nav-nav-button-bg-hover not-aria-[current=page]:hover:text-components-main-nav-nav-button-text',
      'aria-[current=page]:dify-blue-glass-surface aria-[current=page]:z-1',
    ),
  }
  const content = (
    <>
      <NavIcon icon={item.icon} className="group-aria-[current=page]:hidden" />
      <NavIcon icon={item.activeIcon} className="hidden group-aria-[current=page]:block" />
      <span className="min-w-0 truncate group-aria-[current=page]:text-shadow-[0px_0px_8px_var(--color-components-main-nav-glass-text-glow)]">
        {item.label}
      </span>
      {children}
    </>
  )

  // New-window links must preserve the Webapp URL without Console's base path.
  if (isExternal)
    return (
      <a href={href} {...linkProps}>
        {content}
      </a>
    )

  return (
    <Link to={href} preventScrollReset {...prefetchHandlers} {...linkProps}>
      {content}
    </Link>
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

export function MainNavLinkSkeleton() {
  return (
    <div className="flex h-8 items-center gap-2 px-2">
      <Skeleton className="size-5 rounded-md" />
      <SkeletonText className="w-24 system-md-medium" />
    </div>
  )
}

export default MainNavLink
