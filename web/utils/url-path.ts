export function isExternalHref(href: string): boolean {
  return /^[a-z][a-z\d+\-.]*:/i.test(href) || href.startsWith('//')
}

export function normalizePathname(pathname: string): string {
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

export function normalizeInternalHref(href: string): string {
  if (!href.startsWith('/') || href.startsWith('//')) return href
  const suffixIndex = href.search(/[?#]/)
  const rawPathname = (suffixIndex === -1 ? href : href.slice(0, suffixIndex)) || '/'
  const suffix = suffixIndex === -1 ? '' : href.slice(suffixIndex)
  return `${normalizePathname(rawPathname)}${suffix}`
}

export function withBasePath(href: string, basePath: string): string {
  if (!basePath || !href.startsWith('/') || href.startsWith('//')) return href
  if (href === '/') return basePath
  return `${basePath}${href}`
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
  const start = decoded.slice(0, basePath.length)
  return stripBasePath(
    start.toLowerCase() === basePath.toLowerCase()
      ? `${basePath}${decoded.slice(basePath.length)}`
      : decoded,
    basePath,
  )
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
