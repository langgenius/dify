export type OperationRoute = { method: string; path: string }

// Keyed by an operation's own path array, so entries live as long as the operation.
const routes = new WeakMap<readonly string[], OperationRoute>()

/**
 * Lets a compiled operation go through an oRPC link, whose `call` receives only the client path.
 * Returns the path to pass to the link.
 */
export function withOperationRoute(path: readonly string[], route: OperationRoute) {
  routes.set(path, route)
  return path
}

export function operationRoute(path: readonly string[]) {
  const route = routes.get(path)
  if (!route) throw new Error(`Console operation ${path.join('.')} has no compiled route.`)
  return route
}
