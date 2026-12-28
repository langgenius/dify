// @vitest-environment node

import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import {
  getWebAppApiPath,
  getWebAppConversationScopeId,
  getWebAppPublicApiPath,
  parseWebAppAddress,
  removeWebAppBasePath,
  resolveWebAppAddress,
} from './webapp-address'

const deployment = vi.hoisted(() => ({ basePath: '' }))
vi.mock('@/utils/var', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/utils/var')>()),
  get basePath() {
    return deployment.basePath
  },
}))

describe('WebAppAddress', () => {
  afterEach(() => {
    deployment.basePath = ''
    vi.unstubAllGlobals()
  })

  it('removes a deployment prefix only at its route boundary', () => {
    deployment.basePath = '/web'

    expect(removeWebAppBasePath('/web/chat/app')).toBe('/chat/app')
    expect(removeWebAppBasePath('/web')).toBe('/')
    expect(removeWebAppBasePath('/web-other/chat/app')).toBe('/web-other/chat/app')
    expect(parseWebAppAddress('/web/chat/app')).toEqual({ kind: 'default', code: 'app' })
  })

  it('parses ordinary and environment workflow addresses without using the app code format', () => {
    expect(parseWebAppAddress('/workflow/env-prefix-is-still-ordinary')).toEqual({
      kind: 'default',
      code: 'env-prefix-is-still-ordinary',
    })
    expect(parseWebAppAddress('/environment/workflow/workflow-app')).toEqual({
      kind: 'environment',
      code: 'workflow-app',
    })
  })

  it('does not reinterpret an unsupported environment path as an ordinary webapp', () => {
    expect(parseWebAppAddress('/environment/workflow')).toBeNull()
    expect(parseWebAppAddress('/environment/not-a-mode/workflow-app')).toBeNull()
  })

  it('accepts chat addresses under the environment prefix', () => {
    expect(parseWebAppAddress('/environment/chat/chat-app')).toEqual({
      kind: 'environment',
      code: 'chat-app',
    })
  })

  it.each([
    '/chat/chat-app',
    '/chat/chat-app/migrate-conversations',
    '/chat/chat-app/migrate-conversations/',
  ])('keeps the chat app address for %s', (pathname) => {
    expect(parseWebAppAddress(pathname)).toEqual({
      kind: 'default',
      code: 'chat-app',
    })
  })

  it.each([
    '/chat/chat-app/unknown',
    '/chat/chat-app/migrate-conversations/extra',
    '/workflow/chat-app/migrate-conversations',
    '/chatbot/chat-app/migrate-conversations',
    '/environment/chat/chat-app/migrate-conversations',
    '/chat/webapp-signin/migrate-conversations',
  ])('rejects unsupported WebApp subroutes at %s', (pathname) => {
    expect(parseWebAppAddress(pathname)).toBeNull()
  })

  it('uses the migration route app instead of a different redirect target', () => {
    vi.stubGlobal(
      'location',
      new URL(
        'https://example.com/chat/current-app/migrate-conversations?redirect_url=%2Fchat%2Fother-app',
      ),
    )

    expect(resolveWebAppAddress()).toEqual({
      kind: 'default',
      code: 'current-app',
    })
  })

  it('resolves a migration route when returning from WebApp sign-in', () => {
    vi.stubGlobal(
      'location',
      new URL(
        'https://example.com/webapp-signin?redirect_url=%2Fchat%2Fchat-app%2Fmigrate-conversations',
      ),
    )

    expect(resolveWebAppAddress()).toEqual({
      kind: 'default',
      code: 'chat-app',
    })
  })

  it('builds the environment upload and workflow URLs', () => {
    const address = parseWebAppAddress('/environment/workflow/workflow-app')
    expect(getWebAppApiPath(address, '/files/upload')).toBe(
      '/environment/workflow-app/files/upload',
    )
    expect(getWebAppApiPath(address, '/workflows/run')).toBe(
      '/environment/workflow-app/workflows/run',
    )
    expect(getWebAppApiPath(address, '/workflows/tasks/task-1/stop')).toBe(
      '/environment/workflow-app/workflows/tasks/task-1/stop',
    )
  })

  it('routes only environment login status to the environment API', () => {
    const address = parseWebAppAddress('/environment/workflow/workflow-app')

    expect(getWebAppPublicApiPath(address, '/login/status?user_id=user-1')).toBe(
      '/environment/workflow-app/login/status?user_id=user-1',
    )
    expect(getWebAppPublicApiPath(address, '/login')).toBe('/login')
    expect(getWebAppPublicApiPath(address, '/logout')).toBe('/logout')
    expect(getWebAppPublicApiPath(address, '/email-code-login/validity')).toBe(
      '/email-code-login/validity',
    )
    expect(getWebAppPublicApiPath(address, '/forgot-password')).toBe('/forgot-password')
    expect(getWebAppPublicApiPath(address, '/enterprise/sso/members/oidc/login')).toBe(
      '/enterprise/sso/members/oidc/login',
    )
  })

  it('does not resolve a browser address during server rendering', () => {
    vi.stubGlobal('location', undefined)

    expect(resolveWebAppAddress()).toBeNull()
  })

  it('isolates Environment conversations without changing ordinary webapp storage', () => {
    expect(getWebAppConversationScopeId({ kind: 'default', code: 'webapp' }, 'app-1')).toBe('app-1')
    expect(
      getWebAppConversationScopeId({ kind: 'environment', code: 'environment-1' }, 'app-1'),
    ).toBe('environment:environment-1')
    expect(
      getWebAppConversationScopeId({ kind: 'environment', code: 'environment-2' }, 'app-1'),
    ).toBe('environment:environment-2')
  })
})
