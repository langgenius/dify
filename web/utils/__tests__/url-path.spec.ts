import { getRouterPathname } from '../url-path'

describe('getRouterPathname', () => {
  it('keeps the original casing when basePath only matches a non-boundary prefix', () => {
    expect(getRouterPathname('/Dify-Admin/Apps', '/dify')).toBe('/Dify-Admin/Apps')
  })

  it('strips a case-insensitive basePath at a path boundary', () => {
    expect(getRouterPathname('/Dify/Apps', '/dify')).toBe('/Apps')
    expect(getRouterPathname('/DIFY', '/dify')).toBe('/')
  })
})
