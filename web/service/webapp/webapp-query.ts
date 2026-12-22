import type { RouterUtils } from '@orpc/tanstack-query'
import type { QueryKey } from '@tanstack/react-query'
import type { WebAppClient, WebAppClientContext } from './index'
import { RECURSIVE_CLIENT_UNWRAP_KEYS } from '@orpc/client'
import { createPolicyQueryUtils } from '@/service/mutation-policies'
import { invalidateQueryKeys } from '@/service/query-invalidation'

type ScopedQueryOptionsInput = {
  queryKey?: QueryKey
  context?: WebAppClientContext
}

const SCOPED_QUERY_OPTION_METHODS = new Set([
  'queryOptions',
  'infiniteOptions',
  'experimental_streamedOptions',
  'experimental_liveOptions',
])

const PROCEDURE_LEAF_KEYS = new Set([
  'call',
  'key',
  'queryKey',
  'experimental_streamedKey',
  'experimental_liveKey',
  'infiniteKey',
  'mutationKey',
  'mutationOptions',
])

const WEB_APP_QUERY_NAMESPACE = 'webapp'

/** Matches both legacy `['webapp', ...]` keys and generated `webAppQuery` oRPC keys. */
export function isWebAppQueryKey(queryKey: readonly unknown[]) {
  return (
    queryKey[0] === WEB_APP_QUERY_NAMESPACE ||
    (Array.isArray(queryKey[0]) && queryKey[0][0] === WEB_APP_QUERY_NAMESPACE)
  )
}

function isObject(value: unknown): value is object {
  return typeof value === 'object' && value !== null
}

function appendWebAppQueryScope(queryKey: QueryKey, context?: WebAppClientContext): QueryKey {
  if (!context) return queryKey
  const scope: unknown[] = []
  if (context.address !== undefined) scope.push(context.address)
  if (context.authSession !== undefined) scope.push(context.authSession)
  return scope.length > 0 ? [...queryKey, ...scope] : queryKey
}

/**
 * Appends `context.address` and `context.authSession` to generated query keys when a
 * caller omits `queryKey`, keeping the base oRPC `[path, options]` prefix intact for
 * prefix invalidation (`key()`, `queryKey()`).
 */
function withWebAppQueryScope<TUtils extends object>(utils: TUtils): TUtils {
  return new Proxy(utils, {
    get(target, property, receiver) {
      const value: unknown = Reflect.get(target, property, receiver)
      if (
        typeof property !== 'string' ||
        property === 'prototype' ||
        RECURSIVE_CLIENT_UNWRAP_KEYS.has(property)
      )
        return value
      if (SCOPED_QUERY_OPTION_METHODS.has(property) && typeof value === 'function') {
        return (options?: ScopedQueryOptionsInput) => {
          const result = (value as (options?: ScopedQueryOptionsInput) => { queryKey: QueryKey })(
            options,
          )
          if (options?.queryKey !== undefined) return result
          const scopedKey = appendWebAppQueryScope(result.queryKey, options?.context)
          return scopedKey === result.queryKey ? result : { ...result, queryKey: scopedKey }
        }
      }
      if (!PROCEDURE_LEAF_KEYS.has(property) && (isObject(value) || typeof value === 'function'))
        return withWebAppQueryScope(value)
      return value
    },
  })
}

export function createWebAppQuery(client: WebAppClient) {
  // Policies build keys from the router they configure; their callbacks read it lazily.
  const router: { current?: RouterUtils<WebAppClient> } = {}
  const query = new Proxy({} as RouterUtils<WebAppClient>, {
    get: (_target, property) => Reflect.get(router.current!, property),
  })
  const webAppQuery = withWebAppQueryScope(
    createPolicyQueryUtils(client, {
      path: [WEB_APP_QUERY_NAMESPACE],
      experimental_defaults: {
        account: {
          changeEmail: {
            reset: {
              post: {
                mutationOptions: {
                  onSuccess: (_data, _variables, _result, context) =>
                    invalidateQueryKeys(context.client, [query.account.profile.get.key()]),
                },
              },
            },
          },
          profile: {
            patch: {
              mutationOptions: {
                onSuccess: (_data, _variables, _result, context) =>
                  invalidateQueryKeys(context.client, [query.account.profile.get.key()]),
              },
            },
          },
          password: {
            post: {
              mutationOptions: {
                onSuccess: (_data, _variables, _result, context) =>
                  invalidateQueryKeys(context.client, [query.account.profile.get.key()]),
              },
            },
          },
        },
        me: {
          apps: {
            byAppId: {
              delete: {
                mutationOptions: {
                  onSuccess: (_data, _variables, _result, context) =>
                    invalidateQueryKeys(context.client, [query.me.apps.key()]),
                },
              },
              favorite: {
                put: {
                  mutationOptions: {
                    onSuccess: (_data, _variables, _result, context) =>
                      invalidateQueryKeys(context.client, [query.me.apps.key()]),
                  },
                },
                delete: {
                  mutationOptions: {
                    onSuccess: (_data, _variables, _result, context) =>
                      invalidateQueryKeys(context.client, [query.me.apps.key()]),
                  },
                },
              },
            },
          },
          connections: {
            byConnectionKey: {
              delete: {
                mutationOptions: {
                  onSuccess: (_data, _variables, _result, context) =>
                    invalidateQueryKeys(context.client, [
                      query.me.connections.key(),
                      query.me.apps.key(),
                    ]),
                },
              },
            },
          },
        },
        webapp: {
          permission: {
            get: {
              queryOptions: { staleTime: 0, gcTime: 0 },
            },
          },
        },
      },
    }),
  )
  router.current = webAppQuery
  return webAppQuery
}
