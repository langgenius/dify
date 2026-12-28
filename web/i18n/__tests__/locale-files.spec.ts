// @vitest-environment node

import { createI18n } from '../instance'
import { loadLocaleBundle } from '../locale-bundle'
import { fetchNamespace } from '../locale-files'

vi.unmock('react-i18next')
vi.mock('virtual:i18n-locale-files', () => ({
  availableFileNamespaces: new Set(['app-debug', 'common']),
  default: { 'de-DE': '/base/assets/i18n/de-DE.1a', 'fr-FR': '/base/assets/i18n/fr-FR.2b' },
}))

const fetchMock = vi.fn<typeof fetch>()

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => vi.unstubAllGlobals())

it('reads a single namespace next to the bundle of its locale', async () => {
  fetchMock.mockResolvedValue(Response.json({ save: 'Speichern' }))

  await expect(fetchNamespace('de-DE', 'app-debug')).resolves.toEqual({ save: 'Speichern' })
  expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/base/assets/i18n/de-DE.1a/app-debug.json')
})

it('returns an empty object without fetching when a namespace is excluded from the build', async () => {
  await expect(fetchNamespace('de-DE', 'education')).resolves.toEqual({})
  expect(fetchMock).not.toHaveBeenCalled()
})

it('downloads a bundle once for every route that needs it', async () => {
  fetchMock.mockResolvedValue(Response.json({ common: { 'operation.save': 'Speichern' } }))
  const i18n = createI18n('de-DE')

  await Promise.all([loadLocaleBundle(i18n, 'de-DE'), loadLocaleBundle(i18n, 'de-DE')])

  expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/base/assets/i18n/de-DE.1a.json')
  expect(i18n.t(($) => $['operation.save'], { ns: 'common' })).toBe('Speichern')
})

it('downloads a bundle again after a failure', async () => {
  fetchMock.mockResolvedValueOnce(new Response('Not Found', { status: 404 }))
  fetchMock.mockResolvedValueOnce(Response.json({ common: { 'operation.save': 'Enregistrer' } }))
  const i18n = createI18n('fr-FR')

  await expect(loadLocaleBundle(i18n, 'fr-FR')).rejects.toThrow('404')
  await loadLocaleBundle(i18n, 'fr-FR')

  expect(i18n.t(($) => $['operation.save'], { ns: 'common' })).toBe('Enregistrer')
})
