import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { replaceLoginRedirect } from '../login-redirect.client'

describe('replaceLoginRedirect', () => {
  const routerReplace = vi.fn()
  const locationReplace = vi.fn()

  beforeEach(() => {
    vi.stubGlobal('location', {
      href: window.location.href,
      origin: window.location.origin,
      pathname: window.location.pathname,
      search: window.location.search,
      hash: window.location.hash,
      replace: locationReplace,
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it.each([
    ['/', '', '/'],
    ['/apps?tag=agent#latest', '/console', '/apps?tag=agent#latest'],
    ['/console/apps?tag=agent#latest', '/console', '/apps?tag=agent#latest'],
    ['/console?tag=agent#latest', '/console/', '/?tag=agent#latest'],
    ['/console-apps', '/console', '/console-apps'],
    ['/console//evil.example', '/console', '/'],
    ['/console/%2Fevil.example', '/console', '/'],
    ['/console/%252Fevil.example', '/console', '/'],
    ['/console/\\evil.example', '/console', '/'],
  ])(
    'should navigate the internal target %s with basePath %s as %s',
    (href, basePath, expected) => {
      replaceLoginRedirect({ kind: 'internal', href }, routerReplace, basePath)

      expect(routerReplace).toHaveBeenCalledWith(expected)
      expect(locationReplace).not.toHaveBeenCalled()
    },
  )

  it.each(['', '/console'])('navigates to a CSV download directly with basePath %s', (basePath) => {
    const href = `${basePath}/log-exports/cc92669f-d4ce-4799-8cc3-6ec9eed35c35/workflow/7e1a04c1-db70-4b2c-8339-a0059a999bc1/01929139-f338-7ee9-9a54-0f37d0271ab4?auth_retry=1`

    replaceLoginRedirect({ kind: 'internal', href }, routerReplace, basePath)

    expect(locationReplace).toHaveBeenCalledWith(href)
    expect(routerReplace).not.toHaveBeenCalled()
  })

  it('should replace the browser location for an absolute target', () => {
    replaceLoginRedirect(
      { kind: 'absolute', href: 'https://cloud.dify.ai/apps' },
      routerReplace,
      '/console',
    )

    expect(locationReplace).toHaveBeenCalledWith('https://cloud.dify.ai/apps')
    expect(routerReplace).not.toHaveBeenCalled()
  })
})
