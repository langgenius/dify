import type { ComponentProps, MouseEvent, ReactNode } from 'react'
import type { StudioListPath } from './list-navigation-state'
import { createContext, use, useCallback } from 'react'
import { Link, useNavigate } from 'react-router'
import { useRememberStudioListHref } from './list-navigation-state'

type LinkProps = ComponentProps<typeof Link>
type NavigationOptions = Pick<LinkProps, 'replace' | 'preventScrollReset'>

const NavigationContext = createContext<
  ((destination: string, options: NavigationOptions) => void) | null
>(null)

export function StudioListNavigation({
  path,
  href,
  flush,
  children,
}: {
  path: StudioListPath
  href: string
  flush: () => Promise<URLSearchParams>
  children: ReactNode
}) {
  useRememberStudioListHref(path, href)
  const navigate = useNavigate()

  const navigateAfterFlush = useCallback(
    (destination: string, options: NavigationOptions) => {
      // Finish debounced URL writes before creating the detail page's history entry.
      void flush().then(() => navigate(destination, options))
    },
    [flush, navigate],
  )

  return <NavigationContext value={navigateAfterFlush}>{children}</NavigationContext>
}

/** Whether the browser handles the click itself, such as opening the link in a new tab. */
function isBrowserHandledClick(event: MouseEvent<HTMLAnchorElement>) {
  const { target } = event.currentTarget
  return (
    event.button !== 0 ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey ||
    (!!target && target !== '_self')
  )
}

export function StudioListLink({
  href,
  replace,
  preventScrollReset,
  onClick,
  ...props
}: Omit<LinkProps, 'to'> & { href: string }) {
  const navigateAfterFlush = use(NavigationContext)

  return (
    <Link
      {...props}
      to={href}
      replace={replace}
      preventScrollReset={preventScrollReset}
      onClick={(event) => {
        onClick?.(event)
        if (!navigateAfterFlush || event.defaultPrevented || isBrowserHandledClick(event)) return
        event.preventDefault()
        navigateAfterFlush(href, { replace, preventScrollReset })
      }}
    />
  )
}
