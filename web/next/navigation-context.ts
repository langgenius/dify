import { createContext } from 'react'

export type NavigateOptions = {
  scroll?: boolean
}

export type AppRouterInstance = {
  back: () => void
  forward: () => void
  refresh: () => void
  push: (href: string, options?: NavigateOptions) => void
  replace: (href: string, options?: NavigateOptions) => void
  prefetch: (href: string) => void
}

export type RouteParams = Record<string, string | string[] | undefined>

export class ReadonlyURLSearchParams extends URLSearchParams {
  override append(): never {
    throw new Error('Method unavailable on `ReadonlyURLSearchParams`')
  }

  override delete(): never {
    throw new Error('Method unavailable on `ReadonlyURLSearchParams`')
  }

  override set(): never {
    throw new Error('Method unavailable on `ReadonlyURLSearchParams`')
  }

  override sort(): never {
    throw new Error('Method unavailable on `ReadonlyURLSearchParams`')
  }
}

export type TestNavigationContextValue = {
  router: AppRouterInstance
  pathname: string
  searchParams: ReadonlyURLSearchParams
  params: RouteParams
  segments: string[]
}

export const TestNavigationContext = createContext<TestNavigationContextValue | null>(null)
export const StandaloneRouterContext = createContext<Partial<AppRouterInstance> | null>(null)

export class RedirectError extends Error {
  readonly destination: string

  constructor(destination: string) {
    super(`NEXT_REDIRECT:${destination}`)
    this.name = 'RedirectError'
    this.destination = destination
  }
}

export class NotFoundError extends Error {
  constructor() {
    super('NEXT_NOT_FOUND')
    this.name = 'NotFoundError'
  }
}

export function isRedirectError(error: unknown): error is RedirectError {
  return error instanceof RedirectError
}

export function isNotFoundError(error: unknown): error is NotFoundError {
  return error instanceof NotFoundError
}
