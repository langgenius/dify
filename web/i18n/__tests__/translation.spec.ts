const mocks = vi.hoisted(() => ({
  loadResource: vi.fn<(locale: string, namespace: string) => Promise<unknown>>(),
}))

vi.mock('../load-resource', () => ({ loadI18nResource: mocks.loadResource }))

describe('getTranslation', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.resetModules()
    mocks.loadResource.mockImplementation(async (locale: string, namespace: string) => ({
      default:
        namespace === 'common'
          ? locale === 'en-US'
            ? { 'operation.save': 'Save', 'operation.cancel': 'Cancel' }
            : { 'operation.save': '保存', 'operation.cancel': '取消' }
          : {},
    }))
  })

  it('loads only the requested namespace', async () => {
    const { getTranslation } = await import('../translation')
    const { t } = await getTranslation('common')

    expect(t(($) => $['operation.save'])).toBe('Save')
    expect(mocks.loadResource).toHaveBeenCalledExactlyOnceWith('en-US', 'common')
  })

  it('follows the language the application shows', async () => {
    const { getRootI18n } = await import('../instance')
    const { getTranslation } = await import('../translation')
    await getRootI18n().changeLanguage('zh-Hans')
    const { t } = await getTranslation('common')

    expect(t(($) => $['operation.save'])).toBe('保存')
    expect(t(($) => $['operation.cancel'])).toBe('取消')
  })
})
