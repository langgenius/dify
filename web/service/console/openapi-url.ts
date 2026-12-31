// These Python endpoints expect repeated keys; oRPC v1 serializes arrays with indexed keys.
export const repeatedQueryArrayRules = [
  { path: /\/agent$/, fields: ['tag_ids', 'creator_ids'] },
  { path: /\/agent\/invite-options$/, fields: ['tag_ids'] },
  { path: /\/external-agents$/, fields: ['tag_ids'] },
  { path: /\/agent\/[^/]+\/logs$/, fields: ['sources', 'statuses'] },
  { path: /\/agent\/[^/]+\/logs\/[^/]+\/messages$/, fields: ['sources', 'statuses'] },
  { path: /\/apps$/, fields: ['tag_ids', 'creator_ids'] },
  { path: /\/apps\/starred$/, fields: ['tag_ids', 'creator_ids'] },
  { path: /\/apps\/[^/]+\/annotations$/, fields: ['annotation_id'] },
  {
    path: /\/apps\/[^/]+\/(?:(?:chat|completion)-conversations|workflow-app-logs|(?:conversation|workflow)-log-exports\/preview)$/,
    fields: ['end_user_ids', 'account_ids'],
  },
  { path: /\/datasets$/, fields: ['ids', 'tag_ids', 'creator_ids'] },
  { path: /\/datasets\/[^/]+\/documents$/, fields: ['document_id'] },
  { path: /\/datasets\/[^/]+\/documents\/status\/[^/]+\/batch$/, fields: ['document_id'] },
  { path: /\/datasets\/[^/]+\/documents\/[^/]+\/segment\/[^/]+$/, fields: ['segment_id'] },
  { path: /\/datasets\/[^/]+\/documents\/[^/]+\/segments$/, fields: ['segment_id', 'status'] },
  { path: /\/knowledge-fs\/spaces$/, fields: ['creator_ids', 'tag_ids'] },
  { path: /\/trial-apps\/[^/]+\/datasets$/, fields: ['ids'] },
  { path: /\/workspaces\/current\/customized-snippets$/, fields: ['tag_ids', 'creators'] },
  {
    path: /\/workspaces\/current\/human-input\/v2\/contact-options\/batch$/,
    fields: ['contact_ids'],
  },
  { path: /\/workspaces\/current\/human-input\/v2\/contacts\/batch$/, fields: ['contact_ids'] },
  { path: /\/workspaces\/current\/skills$/, fields: ['tag'] },
  { path: /\/workspaces\/current\/plugin\/[^/]+\/list$/, fields: ['tags'] },
  {
    path: /\/workspaces\/current\/tool-provider\/builtin\/[^/]+\/credential\/info$/,
    fields: ['include_credential_ids'],
  },
  {
    path: /\/workspaces\/current\/tool-provider\/builtin\/[^/]+\/credentials$/,
    fields: ['include_credential_ids'],
  },
]

export function normalizeConsoleOpenAPIURL(url: string | URL) {
  const normalizedUrl = new URL(url)
  const rule = repeatedQueryArrayRules.find(({ path }) => path.test(normalizedUrl.pathname))

  for (const field of rule?.fields ?? []) {
    const pattern = new RegExp(`^${field}\\[(\\d+)\\]$`)
    const values: Array<{ index: number; value: string }> = []
    const indexedKeys = new Set<string>()

    for (const [key, value] of normalizedUrl.searchParams) {
      const match = pattern.exec(key)
      if (!match) continue
      indexedKeys.add(key)
      values.push({ index: Number(match[1]), value })
    }

    for (const key of indexedKeys) normalizedUrl.searchParams.delete(key)
    for (const { value } of values.sort((a, b) => a.index - b.index))
      normalizedUrl.searchParams.append(field, value)
  }

  return normalizedUrl.href
}

const mcpProviderDeletePath = /\/workspaces\/current\/tool-provider\/mcp$/

async function readProviderIdFromBody(input: Request, init?: RequestInit): Promise<string | undefined> {
  try {
    let payload: unknown
    if (input.body !== null) payload = await input.clone().json()
    else if (typeof init?.body === 'string') payload = JSON.parse(init.body)
    if (
      typeof payload === 'object' &&
      payload !== null &&
      'provider_id' in payload &&
      typeof payload.provider_id === 'string' &&
      payload.provider_id.length > 0
    ) {
      return payload.provider_id
    }
  } catch {
    // Leave the URL unchanged when the request body is empty or not JSON.
  }
  return undefined
}

/**
 * Normalizes a Console OpenAPI request URL for legacy Python backend parsers, including
 * forwarding `provider_id` as a DELETE query param for API <= 1.17.0 while keeping the JSON body.
 */
export async function normalizeConsoleOpenAPIRequestURL(input: Request, init?: RequestInit) {
  const normalizedUrl = new URL(normalizeConsoleOpenAPIURL(input.url))
  const method = (init?.method ?? input.method).toUpperCase()
  if (
    method === 'DELETE' &&
    mcpProviderDeletePath.test(normalizedUrl.pathname) &&
    !normalizedUrl.searchParams.has('provider_id')
  ) {
    const providerId = await readProviderIdFromBody(input, init)
    if (providerId) normalizedUrl.searchParams.set('provider_id', providerId)
  }
  return normalizedUrl.href
}
