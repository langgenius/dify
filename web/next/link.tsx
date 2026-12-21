import type { AnchorHTMLAttributes, MouseEvent, Ref } from 'react'
import { useContext } from 'react'
import { Link as ReactRouterLink, useInRouterContext } from 'react-router'
import { env } from '@/env'
import { TestNavigationContext } from './navigation-context'

type UrlObject = {
  pathname?: string | null
  query?: Record<string, string | number | boolean | readonly (string | number | boolean)[] | null | undefined> | string | null
  hash?: string | null
}

type LinkNavigateEvent = {
  preventDefault: () => void
}

type LinkProps = Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'href'> & {
  href: string | UrlObject
  replace?: boolean
  scroll?: boolean
  prefetch?: boolean | null
  onNavigate?: (event: LinkNavigateEvent) => void
  ref?: Ref<HTMLAnchorElement>
}

function formatHref(href: string | UrlObject): string {
  if (typeof href === 'string') return href
  const pathname = href.pathname ?? ''
  let search = ''
  if (typeof href.query === 'string') {
    search = href.query.startsWith('?') || !href.query ? href.query : `?${href.query}`
  } else if (href.query) {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(href.query)) {
      if (value === undefined || value === null) continue
      if (Array.isArray(value)) {
        for (const item of value) params.append(key, String(item))
      } else {
        params.set(key, String(value))
      }
    }
    const str = params.toString()
    if (str) search = `?${str}`
  }
  const hash = href.hash ? (href.hash.startsWith('#') ? href.hash : `#${href.hash}`) : ''
  return `${pathname}${search}${hash}`
}

function isExternalHref(href: string): boolean {
  return /^[a-z][a-z\d+\-.]*:/i.test(href) || href.startsWith('//')
}

function isModifiedEvent(event: MouseEvent<HTMLAnchorElement>): boolean {
  const target = event.currentTarget.getAttribute('target')
  return (
    (target && target !== '_self') ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey ||
    event.button !== 0
  )
}

function stripBasePath(href: string): string {
  const basePath = env.NEXT_PUBLIC_BASE_PATH
  if (!basePath || !href.startsWith('/')) return href
  if (href === basePath) return '/'
  if (href.startsWith(`${basePath}/`) || href.startsWith(`${basePath}?`) || href.startsWith(`${basePath}#`))
    return href.slice(basePath.length) || '/'
  return href
}

export default function Link({
  href,
  replace,
  scroll,
  prefetch: _prefetch,
  onClick,
  onNavigate,
  children,
  ref,
  ...rest
}: LinkProps) {
  const resolvedHref = formatHref(href)
  const testCtx = useContext(TestNavigationContext)
  const inRouter = useInRouterContext()

  if (isExternalHref(resolvedHref)) {
    return (
      <a ref={ref} href={resolvedHref} onClick={onClick} {...rest}>
        {children}
      </a>
    )
  }

  if (testCtx || !inRouter) {
    const handleFallbackClick = (event: MouseEvent<HTMLAnchorElement>) => {
      onClick?.(event)
      if (event.defaultPrevented || isModifiedEvent(event)) return
      if (onNavigate) {
        let navigatePrevented = false
        onNavigate({
          preventDefault: () => {
            navigatePrevented = true
          },
        })
        if (navigatePrevented) {
          event.preventDefault()
          return
        }
      }
      event.preventDefault()
      if (testCtx) {
        if (replace) testCtx.router.replace(resolvedHref, { scroll })
        else testCtx.router.push(resolvedHref, { scroll })
      }
    }

    return (
      <a ref={ref} href={resolvedHref} onClick={handleFallbackClick} {...rest}>
        {children}
      </a>
    )
  }

  const handleRouterClick = (event: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(event)
    if (event.defaultPrevented || isModifiedEvent(event) || !onNavigate) return
    let navigatePrevented = false
    onNavigate({
      preventDefault: () => {
        navigatePrevented = true
      },
    })
    if (navigatePrevented) event.preventDefault()
  }

  return (
    <ReactRouterLink
      ref={ref}
      to={stripBasePath(resolvedHref)}
      replace={replace}
      preventScrollReset={scroll === false}
      onClick={handleRouterClick}
      {...rest}
    >
      {children}
    </ReactRouterLink>
  )
}
