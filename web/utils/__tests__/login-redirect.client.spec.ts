import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { replaceLoginRedirect } from '../login-redirect.client'

describe('replaceLoginRedirect', () => {
  const navigate = vi.fn()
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
      replaceLoginRedirect({ kind: 'internal', href }, navigate, basePath)

      expect(navigate).toHaveBeenCalledWith(expected, { replace: true })
      expect(locationReplace).not.toHaveBeenCalled()
    },
  )

  it.each(['', '/console'])(
    'navigates to a log export route inside the SPA with basePath %s',
    (basePath) => {
      const targetPath =
        '/log-exports/cc92669f-d4ce-4799-8cc3-6ec9eed35c35/workflow/7e1a04c1-db70-4b2c-8339-a0059a999bc1/01929139-f338-7ee9-9a54-0f37d0271ab4'
      const href = `${basePath}${targetPath}`

      replaceLoginRedirect({ kind: 'internal', href }, navigate, basePath)

      expect(navigate).toHaveBeenCalledWith(targetPath, { replace: true })
      expect(locationReplace).not.toHaveBeenCalled()
    },
  )

  it('should replace the browser location for an absolute target', () => {
    replaceLoginRedirect(
      { kind: 'absolute', href: 'https://cloud.dify.ai/apps' },
      navigate,
      '/console',
    )

    expect(locationReplace).toHaveBeenCalledWith('https://cloud.dify.ai/apps')
    expect(navigate).not.toHaveBeenCalled()
  })
})
