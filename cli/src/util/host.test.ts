import { describe, expect, it } from 'vite-plus/test'
import { parseUnixServer } from './host'

describe('parseUnixServer', () => {
  it('returns undefined for non-http+unix schemes', () => {
    expect(parseUnixServer('https://dify.example')).toBeUndefined()
    expect(parseUnixServer('http://127.0.0.1:5001/subpath')).toBeUndefined()
    expect(parseUnixServer('ftp://example.com')).toBeUndefined()
    expect(parseUnixServer('not a url')).toBeUndefined()
  })

  it('parses socket path and base path while preserving case', () => {
    expect(parseUnixServer('http+unix://%2FVar%2FRun%2FProxy.sock/difyctl')).toEqual({
      socketPath: '/Var/Run/Proxy.sock',
      basePath: '/difyctl',
    })
  })

  it('normalizes trailing slashes and root basePath to empty string', () => {
    expect(parseUnixServer('http+unix://%2Ftmp%2Fproxy.sock')).toEqual({
      socketPath: '/tmp/proxy.sock',
      basePath: '',
    })
    expect(parseUnixServer('http+unix://%2Ftmp%2Fproxy.sock/')).toEqual({
      socketPath: '/tmp/proxy.sock',
      basePath: '',
    })
    expect(parseUnixServer('http+unix://%2Ftmp%2Fproxy.sock/difyctl///')).toEqual({
      socketPath: '/tmp/proxy.sock',
      basePath: '/difyctl',
    })
  })

  it.each([
    ['empty host', 'http+unix:///difyctl'],
    ['missing authority', 'http+unix:/tmp/proxy.sock'],
    ['username', 'http+unix://user@%2Ftmp%2Fproxy.sock/difyctl'],
    ['password', 'http+unix://:pass@%2Ftmp%2Fproxy.sock/difyctl'],
    ['port', 'http+unix://%2Ftmp%2Fproxy.sock:8080/difyctl'],
    ['query', 'http+unix://%2Ftmp%2Fproxy.sock/difyctl?a=1'],
    ['hash', 'http+unix://%2Ftmp%2Fproxy.sock/difyctl#frag'],
    ['invalid percent encoding', 'http+unix://%ZZ/difyctl'],
    ['relative socket path', 'http+unix://tmp%2Fproxy.sock/difyctl'],
    ['root slash only', 'http+unix://%2F/difyctl'],
    ['NUL byte in socket path', 'http+unix://%2Ftmp%2Fproxy%00.sock/difyctl'],
  ])('rejects invalid http+unix URL (%s)', (_label, input) => {
    expect(() => parseUnixServer(input)).toThrow(
      expect.objectContaining({ code: 'usage_invalid_flag' }),
    )
  })
})
