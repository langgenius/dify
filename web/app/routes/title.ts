import type { SelectorParam } from 'i18next'
import type { Namespace } from '@/i18n/resources'
import { getTranslation } from '@/i18n/translation'

export type RouteTitleArgs = {
  readonly params: Readonly<Record<string, string | undefined>>
  readonly searchParams: URLSearchParams
}

export type RouteTitleResolver = (args: RouteTitleArgs) => string | Promise<string>

export type RouteTitle = RouteTitleResolver

/**
 * Declares a static localized document title for a React Router route `handle`.
 * Tracked statically by `i18nAnalysisPlugin` in `vite.config.ts`.
 */
export function routeTitle<const T extends Namespace>(
  namespace: T,
  selector: SelectorParam<T>,
): RouteTitle {
  return async () => {
    const { t } = await getTranslation(namespace)
    return t(selector, { ns: namespace })
  }
}

/** Resolves a route `handle.title` into a localized title string. */
export async function resolveRouteTitle(title: RouteTitle, args: RouteTitleArgs): Promise<string> {
  return title(args)
}
