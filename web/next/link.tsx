import type { AnchorHTMLAttributes, MouseEvent, Ref } from 'react'
import { useContext } from 'react'
import { Link as ReactRouterLink, useInRouterContext } from 'react-router'
import { env } from '@/env'
import { isExternalHref, normalizeInternalHref, withBasePath } from '@/utils/url-path'
import { StandaloneRouterContext, TestNavigationContext } from './navigation-context'

type UrlObject = {
  pathname?: string | null
  query?:
    | Record<
        string,
        string | number | boolean | readonly (string | number | boolean)[] | null | undefined
      >
    | string
    | null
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

function isModifiedEvent(event: MouseEvent<HTMLAnchorElement>): boolean {
  const target = event.currentTarget.getAttribute('target')
  return Boolean(
    (target && target !== '_self') ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      event.button !== 0,
  )
}

function shouldCancelOnNavigate(
  event: MouseEvent<HTMLAnchorElement>,
  onNavigate?: (event: LinkNavigateEvent) => void,
): boolean {
  if (!onNavigate) return false
  let prevented = false
  onNavigate({
    preventDefault: () => {
      prevented = true
    },
  })
  if (prevented) event.preventDefault()
  return prevented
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
  const rawHref = formatHref(href)
  const resolvedHref = isExternalHref(rawHref) ? rawHref : normalizeInternalHref(rawHref)
  const testCtx = useContext(TestNavigationContext)
  const standaloneRouter = useContext(StandaloneRouterContext)
  const inRouter = useInRouterContext()

  if (isExternalHref(resolvedHref)) {
    return (
      <a ref={ref} href={resolvedHref} onClick={onClick} {...rest}>
        {children}
      </a>
    )
  }

  if (testCtx || !inRouter) {
    const basePath = env.NEXT_PUBLIC_BASE_PATH
    const fallbackHref =
      testCtx || standaloneRouter ? resolvedHref : withBasePath(resolvedHref, basePath)

    const handleFallbackClick = (event: MouseEvent<HTMLAnchorElement>) => {
      onClick?.(event)
      if (event.defaultPrevented || isModifiedEvent(event)) return
      if (shouldCancelOnNavigate(event, onNavigate)) return
      if (testCtx) {
        event.preventDefault()
        if (replace) testCtx.router.replace(resolvedHref, { scroll })
        else testCtx.router.push(resolvedHref, { scroll })
        return
      }
      if (standaloneRouter) {
        const handler = replace ? standaloneRouter.replace : standaloneRouter.push
        if (handler) {
          event.preventDefault()
          handler(resolvedHref, { scroll })
          return
        }
      }
      if (process.env.NODE_ENV === 'test') {
        event.preventDefault()
        return
      }
      if (replace && typeof window !== 'undefined') {
        event.preventDefault()
        window.location.replace(withBasePath(resolvedHref, basePath))
      }
    }

    return (
      <a ref={ref} href={fallbackHref} onClick={handleFallbackClick} {...rest}>
        {children}
      </a>
    )
  }

  const handleRouterClick = (event: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(event)
    if (event.defaultPrevented || isModifiedEvent(event)) return
    shouldCancelOnNavigate(event, onNavigate)
  }

  return (
    <ReactRouterLink
      ref={ref}
      to={resolvedHref}
      replace={replace}
      preventScrollReset={scroll === false}
      onClick={handleRouterClick}
      {...rest}
    >
      {children}
    </ReactRouterLink>
  )
}
