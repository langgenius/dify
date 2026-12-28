// @vitest-environment node

import { isPrivateOrLocalAddress, validateRedirectUrl } from './urlValidation'

describe('validateRedirectUrl', () => {
  it.each([
    'javascript:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'file:///etc/passwd',
    'ftp://example.com',
    'vbscript:msgbox(1)',
  ])('rejects a non-HTTP authorization URL: %s', (url) => {
    expect(() => validateRedirectUrl(url)).toThrow('Authorization URL must be HTTP or HTTPS')
  })

  it.each(['not a url', '', '//example.com'])('rejects invalid or non-absolute URLs: %s', (url) => {
    expect(() => validateRedirectUrl(url)).toThrow('Invalid URL')
  })

  it.each(['http://example.com', 'https://example.com?redirect=http://other.example#section'])(
    'accepts an absolute HTTP(S) URL: %s',
    (url) => expect(() => validateRedirectUrl(url)).not.toThrow(),
  )
})

describe('isPrivateOrLocalAddress', () => {
  it('should detect IPv6 loopback and unspecified addresses', () => {
    expect(isPrivateOrLocalAddress('http://[::1]:8080/webhook')).toBe(true)
    expect(isPrivateOrLocalAddress('http://[0:0:0:0:0:0:0:1]/')).toBe(true)
    expect(isPrivateOrLocalAddress('http://[::]/')).toBe(true)
  })

  it('should detect IPv6 unique local and link-local ranges', () => {
    expect(isPrivateOrLocalAddress('http://[fc00::1]/')).toBe(true)
    expect(isPrivateOrLocalAddress('http://[fd00::1]/')).toBe(true)
    expect(isPrivateOrLocalAddress('http://[FD00::1]/')).toBe(true)
    expect(isPrivateOrLocalAddress('http://[fe80::1]/')).toBe(true)
  })

  it('should detect the whole 127.0.0.0/8 loopback range', () => {
    expect(isPrivateOrLocalAddress('http://127.0.0.1')).toBe(true)
    expect(isPrivateOrLocalAddress('http://127.0.0.2')).toBe(true)
    expect(isPrivateOrLocalAddress('http://127.1.2.3:5001')).toBe(true)
  })

  it('should detect the unspecified IPv4 address', () => {
    expect(isPrivateOrLocalAddress('http://0.0.0.0')).toBe(true)
  })

  it('should detect localhost and .local domains', () => {
    expect(isPrivateOrLocalAddress('http://localhost:3000')).toBe(true)
    expect(isPrivateOrLocalAddress('http://my-box.local')).toBe(true)
  })

  it('should detect private IPv4 ranges', () => {
    expect(isPrivateOrLocalAddress('http://10.1.2.3')).toBe(true)
    expect(isPrivateOrLocalAddress('http://172.16.0.1')).toBe(true)
    expect(isPrivateOrLocalAddress('http://172.31.255.254')).toBe(true)
    expect(isPrivateOrLocalAddress('http://192.168.1.1')).toBe(true)
    expect(isPrivateOrLocalAddress('http://169.254.1.1')).toBe(true)
  })

  it('should not flag public addresses', () => {
    expect(isPrivateOrLocalAddress('https://example.com')).toBe(false)
    expect(isPrivateOrLocalAddress('https://8.8.8.8')).toBe(false)
    expect(isPrivateOrLocalAddress('http://172.15.0.1')).toBe(false)
    expect(isPrivateOrLocalAddress('http://172.32.0.1')).toBe(false)
    expect(isPrivateOrLocalAddress('http://[2001:db8::1]/')).toBe(false)
  })

  it('should return false for malformed URLs', () => {
    expect(isPrivateOrLocalAddress('not a url')).toBe(false)
    expect(isPrivateOrLocalAddress('')).toBe(false)
  })
})
