import type { ComponentProps } from 'react'
import type { NavigateOptions, Params, To } from 'react-router'
import { useMemo } from 'react'
import { vi } from 'vite-plus/test'

type ReactRouter = typeof import('react-router')

type Navigation = {
  push?: (href: string, options?: { preventScrollReset: true }) => void
  replace?: (href: string, options?: { preventScrollReset: true }) => void
  back?: () => void
}

type RouterMockOptions = {
  /** Spies for `navigate(to)`, `navigate(to, { replace: true })` and `navigate(-1)`. */
  navigation?: () => Navigation
  pathname?: () => string
  searchParams?: () => Pick<URLSearchParams, 'get'>
  params?: () => Params
}

/**
 * A `react-router` module for component tests that render without a router. Hooks without an option,
 * and links, use the surrounding router when the test renders one, and `window.location` otherwise.
 *
 * Prefer `createTestNavigation` for new tests: it runs the real hooks.
 */
export function createRouterMock(
  actual: ReactRouter,
  options: RouterMockOptions = {},
): ReactRouter {
  const toHref = (to: To) => (typeof to === 'string' ? to : actual.createPath(to))

  function useNavigate() {
    const inRouter = actual.useInRouterContext()
    const routerNavigate = inRouter && !options.navigation ? actual.useNavigate() : undefined
    const { push, replace, back } = options.navigation?.() ?? {}
    const navigate = useMemo(
      () => (to: To | number, navigateOptions?: NavigateOptions) => {
        if (typeof to === 'number') {
          back?.()
          return
        }
        const go = navigateOptions?.replace ? replace : push
        if (navigateOptions?.preventScrollReset) go?.(toHref(to), { preventScrollReset: true })
        else go?.(toHref(to))
      },
      [push, replace, back],
    )
    return routerNavigate ?? navigate
  }

  function useLocation() {
    const routerLocation = actual.useInRouterContext() ? actual.useLocation() : undefined
    // Tests of server rendering remove `window`.
    const browserLocation = globalThis.window?.location
    const searchParams = options.searchParams?.()
    const search =
      searchParams instanceof URLSearchParams
        ? searchParams.size
          ? `?${searchParams}`
          : ''
        : (routerLocation?.search ?? browserLocation?.search ?? '')
    return {
      state: null,
      key: 'default',
      hash: browserLocation?.hash ?? '',
      ...routerLocation,
      pathname:
        options.pathname?.() ?? routerLocation?.pathname ?? browserLocation?.pathname ?? '/',
      search,
    }
  }

  function useSearchParams() {
    const { search } = useLocation()
    const locationSearchParams = useMemo(() => new URLSearchParams(search), [search])
    return [options.searchParams?.() ?? locationSearchParams, vi.fn()]
  }

  function useParams() {
    const routerParams = actual.useInRouterContext() ? actual.useParams() : {}
    return options.params?.() ?? routerParams
  }

  function Link(props: ComponentProps<ReactRouter['Link']>) {
    if (actual.useInRouterContext()) return <actual.Link {...props} />
    const {
      to,
      children,
      replace: _replace,
      preventScrollReset: _preventScrollReset,
      ...anchorProps
    } = props
    return (
      <a
        {...anchorProps}
        href={toHref(to)}
        onClick={(event) => {
          anchorProps.onClick?.(event)
          // The test page must stay loaded.
          event.preventDefault()
        }}
      >
        {children}
      </a>
    )
  }

  return {
    ...actual,
    useNavigate,
    useLocation,
    useSearchParams,
    useParams,
    Link,
  } as ReactRouter
}
