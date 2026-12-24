import type { Params, RouteObject } from 'react-router'
import { redirect, replace } from 'react-router'

type RedirectArgs = { params: Params; searchParams: URLSearchParams }

/**
 * A route that only leads to another one. Being a middleware, it runs before every loader, so the
 * loaders run once, for the destination.
 */
export const redirectRoute = (
  getDestination: (args: RedirectArgs) => string | Promise<string>,
): Pick<RouteObject, 'middleware'> => ({
  middleware: [
    async ({ params, request }) => {
      const { pathname, search, searchParams } = new URL(request.url)
      const destination = await getDestination({ params, searchParams })
      // The address bar shows this URL already when the visit started here. It must leave the
      // history then, or the back button would lead here and be redirected again.
      const isInHistory = window.location.pathname === pathname && window.location.search === search
      // oxlint-disable-next-line typescript/only-throw-error -- React Router takes a thrown redirect.
      throw isInHistory ? replace(destination) : redirect(destination)
    },
  ],
})
