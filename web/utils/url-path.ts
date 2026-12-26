function normalizePathname(pathname: string): string {
  return pathname.length > 1 ? pathname.replace(/\/+$/, '') || '/' : pathname
}

/** Collapses repeated slashes and drops the trailing one, so the result never names another host. */
export function canonicalizeRedirectPathname(pathname: string): string {
  return normalizePathname(pathname.replace(/\/{2,}/g, '/'))
}

/** Decodes a pathname the way the client router does before it matches routes. */
function decodePathname(pathname: string): string {
  try {
    return pathname
      .split('/')
      .map((segment) => decodeURIComponent(segment).replaceAll('/', '%2F'))
      .join('/')
  } catch {
    return pathname
  }
}

export function tryStripBasePath(pathname: string, basePath: string): string | null {
  if (!basePath) return pathname
  if (pathname === basePath) return '/'
  if (
    pathname.startsWith(`${basePath}/`) ||
    pathname.startsWith(`${basePath}?`) ||
    pathname.startsWith(`${basePath}#`)
  ) {
    return pathname.slice(basePath.length) || '/'
  }
  return null
}

export function stripBasePath(pathname: string, basePath: string): string {
  return tryStripBasePath(pathname, basePath) ?? pathname
}

/** The pathname the client router matches: decoded, and without the base path in any case. */
export function getRouterPathname(pathname: string, basePath: string): string {
  const decoded = decodePathname(pathname)
  if (!basePath) return decoded
  const start = decoded.slice(0, basePath.length)
  if (start.toLowerCase() !== basePath.toLowerCase()) return decoded
  return tryStripBasePath(`${basePath}${decoded.slice(basePath.length)}`, basePath) ?? decoded
}

/** Splits the `*` param of a splat route into its path segments. */
export function splitSplat(splat: string | undefined): string[] | undefined {
  const segments = splat?.split('/').filter(Boolean)
  return segments?.length ? segments : undefined
}

export function searchParamsToRecord(
  searchParams: URLSearchParams,
): Record<string, string | string[] | undefined> {
  const record: Record<string, string | string[] | undefined> = {}
  for (const key of new Set(searchParams.keys())) {
    const values = searchParams.getAll(key)
    record[key] = values.length > 1 ? values : values[0]
  }
  return record
}
