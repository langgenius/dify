import { QueryObserver } from '@tanstack/react-query'
import { getQueryClient } from '@/app/get-query-client'
import { consoleQuery } from '@/service/console'
import { isErrorHandled } from '@/service/handled-error'
import { captureRequestGuard } from '@/service/request-guard'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createAppDetailFixture } from '@/test/fixtures/app'
import {
  appAccessErrorAtom,
  appAccessStore,
  captureAppAccessRequest,
  captureAppAccessScope,
  getAppAccessScopeKey,
  handleAppAccessError,
  hasAppAccessError,
  isAppAccessError,
  isAppAccessScopeCurrent,
} from '../state'

const denied = { code: 'ip_access_denied', client_ip: '203.0.113.42' }
const navigate = (path: string) => {
  window.history.replaceState({}, '', path)
  return captureAppAccessScope()
}

describe('WebApp IP denial scope', () => {
  beforeEach(() => {
    navigate('/')
  })

  it.each([
    ['/workflow/app', 'webapp:default:app'],
    ['/chat/app', 'webapp:default:app'],
    ['/chatbot/app', 'webapp:default:app'],
    ['/completion/app', 'webapp:default:app'],
    ['/agent/app', 'webapp:default:app'],
    ['/environment/chat/app', 'webapp:environment:app'],
    ['/environment/workflow/app', 'webapp:environment:app'],
    ['/form/token', 'form:token'],
  ])('scopes the public entry %s', (path, expected) => {
    expect(navigate(path)?.key).toBe(expected)
  })

  it('resolves a validated sign-in target without scoping console or external redirects', () => {
    const { origin } = window.location
    expect(getAppAccessScopeKey('/webapp-signin', '?redirect_url=%2Fchat%2Fapp', origin)).toBe(
      'webapp:default:app',
    )
    expect(getAppAccessScopeKey('/apps', '?redirect_url=%2Fchat%2Fapp', origin)).toBeNull()
    expect(
      getAppAccessScopeKey(
        '/webapp-signin',
        '?redirect_url=https://untrusted.example/chat/app',
        origin,
      ),
    ).toBeNull()
  })

  it('keeps one denial across concurrent requests and conversation query changes', () => {
    const scope = navigate('/chat/app')
    const error = new Response('', { status: 403 })
    expect(handleAppAccessError(403, denied, scope, error)).toBe(true)
    const firstDenial = appAccessStore.get(appAccessErrorAtom)

    const sameScope = navigate('/chat/app?conversation=second')
    handleAppAccessError(403, denied, sameScope)

    expect(sameScope).toBe(scope)
    expect(appAccessStore.get(appAccessErrorAtom)).toBe(firstDenial)
    expect(hasAppAccessError(scope)).toBe(true)
    expect(isAppAccessError(error)).toBe(true)
  })

  it('ignores a late denial even after navigating back to the same app', () => {
    const previousVisit = navigate('/chat/app')
    navigate('/chat/other-app')
    const currentVisit = navigate('/chat/app')
    const error = new Response('', { status: 403 })

    expect(handleAppAccessError(403, denied, previousVisit, error)).toBe(true)
    expect(isAppAccessScopeCurrent(previousVisit)).toBe(false)
    expect(hasAppAccessError(currentVisit)).toBe(false)
    expect(isAppAccessError(error)).toBe(true)
  })

  it('does not carry a denial into another app or HITL form', () => {
    handleAppAccessError(403, denied, navigate('/chat/app'))
    const other = navigate('/form/token')

    expect(hasAppAccessError(other)).toBe(false)
    expect(appAccessStore.get(appAccessErrorAtom)).toBeNull()
  })

  it('marks a quota-disabled Web App response as the current visitor-facing error', () => {
    const scope = navigate('/chat/quota-disabled')
    const error = new Response('', { status: 403 })

    expect(handleAppAccessError(403, { code: 'webapp_disabled' }, scope, error)).toBe(true)
    expect(appAccessStore.get(appAccessErrorAtom)?.reason).toBe('webapp_disabled')
    expect(isAppAccessError(error)).toBe(true)
  })

  it.each([
    ['/app/quota-disabled/workflow', 'app_disabled'],
    ['/agents/quota-disabled/access', 'agent_disabled'],
  ])(
    'lets %s show a restricted detail view while other requests remain available',
    (path, code) => {
      const scope = navigate(path)
      const error = { status: 403, code }

      expect(handleAppAccessError(403, error, scope, error, true)).toBe(true)
      expect(isErrorHandled(error)).toBe(true)
      expect(hasAppAccessError(scope)).toBe(false)
    },
  )

  it.each([
    {
      route: '/app/quota-disabled/workflow',
      api: '/console/api/apps/quota-disabled',
      suffix: '/workflows/draft',
      code: 'app_disabled',
      detail: createAppDetailFixture({ id: 'quota-disabled' }),
      detailKey: consoleQuery.apps.byAppId.get.queryKey({
        input: { params: { app_id: 'quota-disabled' } },
      }),
    },
    {
      route: '/agents/quota-disabled/configure',
      api: '/console/api/agent/quota-disabled',
      suffix: '/composer',
      code: 'agent_disabled',
      detail: createAgentFixture({ id: 'quota-disabled' }),
      detailKey: consoleQuery.agent.byAgentId.get.queryKey({
        input: { params: { agent_id: 'quota-disabled' } },
      }),
    },
  ])(
    'rechecks $route when a protected request encounters a quota lock',
    async ({ route, api, suffix, code, detail, detailKey }) => {
      navigate(route)
      const client = getQueryClient()
      const queryFn = vi.fn(async () => detail)
      client.setQueryData(detailKey, detail)
      const observer = new QueryObserver(client, { queryKey: detailKey, queryFn })
      const unsubscribe = observer.subscribe(() => {})
      onTestFinished(() => {
        unsubscribe()
        client.removeQueries({ queryKey: detailKey, exact: true })
      })

      const detailRequest = captureRequestGuard(api, false, 'GET')
      const protectedRequest = captureRequestGuard(`${api}${suffix}`, false, 'POST')
      const lock = { code }
      expect(detailRequest?.handleError(403, lock, lock)).toBe(true)
      expect(queryFn).not.toHaveBeenCalled()

      expect(protectedRequest?.handleError(403, lock, lock)).toBe(true)
      expect(protectedRequest?.handleError(403, lock, lock)).toBe(true)
      await vi.waitFor(() => expect(observer.getCurrentResult().isFetching).toBe(false))
      expect(queryFn).toHaveBeenCalledTimes(1)

      navigate('/apps')
      navigate(route)
      expect(protectedRequest?.handleError(403, lock, lock)).toBe(true)
      expect(queryFn).toHaveBeenCalledTimes(1)
    },
  )

  it.each([
    [401, { code: 'unauthorized' }],
    [403, { code: 'web_app_access_denied' }],
    [503, { code: 'policy_unavailable' }],
  ])('leaves %s %j to its existing error owner', (status, body) => {
    const scope = navigate('/workflow/app')
    expect(handleAppAccessError(status, body, scope)).toBe(false)
    expect(hasAppAccessError(scope)).toBe(false)
  })

  it('does not suppress an unhandled console error with the same error code', () => {
    const scope = navigate('/apps')
    const error = { status: 403, response: denied }
    expect(handleAppAccessError(403, denied, scope, error)).toBe(false)
    expect(isAppAccessError(error)).toBe(false)
  })

  it.each(['/app/missing/workflow', '/agents/missing/access'])(
    'leaves a missing console resource at %s to its layout redirect',
    (path) => {
      const scope = navigate(path)
      const error = { status: 404, code: 'app_not_found' }
      expect(handleAppAccessError(404, error, scope, error, true)).toBe(false)
      expect(isAppAccessError(error)).toBe(false)
      expect(hasAppAccessError(scope)).toBe(false)
    },
  )
})

describe('application identity request matching', () => {
  it.each([
    ['/app/one/workflow', '/console/api/apps/one', false, true, true],
    ['/app/one/workflow', '/apps/two', false, false, false],
    ['/app/one/workflow', '/apps/one/workflows/draft', false, true, false],
    ['/agents/one/access', '/console/api/agent/one', false, true, true],
    ['/explore/installed/one', '/installed-apps/one/parameters', false, true, true],
    ['/chat/one', '/site', true, true, true],
    ['/chat/one', '/webapp/access-mode?appCode=two', true, false, false],
    ['/environment/agent/one', '/environment/two/site', true, false, false],
    ['/chat/one', '/conversations/missing/messages', true, true, false],
    ['/form/token', '/form/human_input/token', true, true, false],
  ])('scopes %s requesting %s', (route, url, isPublic, scoped, identity) => {
    navigate(route)
    const result = captureAppAccessRequest(url, isPublic)
    expect(Boolean(result.scope)).toBe(scoped)
    expect(result.appIdentity).toBe(identity)
  })
})
