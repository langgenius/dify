import type { ReactElement } from 'react'
import { act, render as renderWithoutRouter, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createInstance } from 'i18next'
import { useQueryState } from 'nuqs'
import { renderToString } from 'react-dom/server'
import { I18nextProvider } from 'react-i18next'
import { MemoryRouter } from 'react-router'
import arCommon from '@/i18n/locales/ar-TN/common.json'
import arLogin from '@/i18n/locales/ar-TN/login.json'
import arShare from '@/i18n/locales/ar-TN/share.json'
import enCommon from '@/i18n/locales/en-US/common.json'
import enLogin from '@/i18n/locales/en-US/login.json'
import enShare from '@/i18n/locales/en-US/share.json'
import jaCommon from '@/i18n/locales/ja-JP/common.json'
import jaLogin from '@/i18n/locales/ja-JP/login.json'
import jaShare from '@/i18n/locales/ja-JP/share.json'
import zhLogin from '@/i18n/locales/zh-Hans/login.json'
import zhShare from '@/i18n/locales/zh-Hans/share.json'
import { createBrowserRouterWrapper } from '@/test/browser-router'
import { getBrowserLocale } from '../locale'
import AppNotAccessible from '../view'

vi.unmock('react-i18next')
vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>(), {
    pathname: () => window.location.pathname,
  })
})

const render = (ui: ReactElement) => renderWithoutRouter(ui, { wrapper: MemoryRouter })

beforeEach(() => {
  document.documentElement.lang = 'zh-Hans'
  document.documentElement.dir = 'ltr'
  window.history.replaceState({}, '', '/chat/app')
  vi.spyOn(navigator, 'languages', 'get').mockReturnValue(['en-US'])
  document.title = 'Previous title'
  document.cookie = 'locale=zh-Hans'
})
afterEach(() => vi.restoreAllMocks())

it('server-renders the document title text and IP from preloaded browser-language resources', () => {
  const html = renderToString(
    <MemoryRouter>
      <AppNotAccessible
        clientIp="192.0.2.81"
        initialLocale="ja-JP"
        initialResources={{
          'en-US': { share: enShare, common: enCommon, login: enLogin },
          'ja-JP': { share: jaShare, common: jaCommon, login: jaLogin },
        }}
      />
    </MemoryRouter>,
  )
  expect(html).toMatch(new RegExp(`<h1[^>]*>${jaShare['appNotAccessible.title']}</h1>`))
  expect(html).toMatch(/<code[^>]*>192\.0\.2\.81<\/code>/)
  expect(html).not.toContain(enShare['appNotAccessible.title'])
})

it.each([
  ['en-GB', enShare, enLogin],
  ['zh-CN', zhShare, zhLogin],
  ['ja', jaShare, jaLogin],
])('uses browser language %s for exact page and document copy', async (language, copy, login) => {
  vi.spyOn(navigator, 'languages', 'get').mockReturnValue([language])
  const parent = createInstance()
  await parent.init({ lng: 'zh-Hans' })
  render(
    <I18nextProvider i18n={parent}>
      <AppNotAccessible clientIp="2001:db8::12" />
    </I18nextProvider>,
  )
  expect(
    await screen.findByRole('heading', { name: copy['appNotAccessible.title'] }),
  ).toBeInTheDocument()
  expect(screen.getByText(copy['appNotAccessible.description'])).toBeInTheDocument()
  expect(screen.getByRole('link', { name: login.signBtn })).toHaveAttribute(
    'href',
    '/signin?redirect_url=%2Fchat%2Fapp',
  )
  expect(screen.getByText('2001:db8::12', { selector: 'code' }).closest('p')?.textContent).toBe(
    copy['appNotAccessible.ipAddress'].replace('<ip>{{ip}}</ip>', '2001:db8::12'),
  )
  await waitFor(() => expect(document.title).toBe(copy['appNotAccessible.documentTitle']))
  expect(parent.language).toBe('zh-Hans')
})

it.each([undefined, '', 'unknown', '203.0.113.1, 192.0.2.1', '999.1.1.1'])(
  'omits the IP sentence for %s',
  async (clientIp) => {
    render(<AppNotAccessible clientIp={clientIp} />)
    await screen.findByRole('heading', { name: enShare['appNotAccessible.title'] })
    expect(screen.queryByText(/Your IP address/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /retry/i })).not.toBeInTheDocument()
  },
)

it.each([
  { syncDocument: false, expectedDocumentLocale: 'zh-Hans', expectedDirection: 'ltr' },
  { syncDocument: true, expectedDocumentLocale: 'ar-TN', expectedDirection: 'rtl' },
])(
  'changes error-page language without persisting console preferences (document owner: $syncDocument)',
  async ({ syncDocument, expectedDocumentLocale, expectedDirection }) => {
    const user = userEvent.setup()
    const { unmount } = render(
      <AppNotAccessible syncDocument={syncDocument} clientIp="203.0.113.8" />,
    )
    await user.click(await screen.findByRole('button', { name: 'English' }))
    await user.click(screen.getByRole('menuitemradio', { name: 'العربية (تونس)' }))
    expect(
      await screen.findByRole('heading', { name: arShare['appNotAccessible.title'] }),
    ).toBeInTheDocument()
    await waitFor(() => expect(document.title).toBe(arShare['appNotAccessible.documentTitle']))
    expect(screen.getByText('203.0.113.8', { selector: 'code' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: arLogin.signBtn })).toHaveAttribute(
      'href',
      '/signin?redirect_url=%2Fchat%2Fapp',
    )
    expect(document.cookie).toContain('locale=zh-Hans')
    expect(document.documentElement.lang).toBe(expectedDocumentLocale)
    expect(document.documentElement.dir).toBe(expectedDirection)
    unmount()
    expect(document.title).toBe('Previous title')
  },
)

it.each([
  { name: 'the whole window for a page', embedded: false, startupScreens: 1 },
  { name: 'only its own area in a dialog', embedded: true, startupScreens: 0 },
])('covers $name while its texts load', async ({ embedded, startupScreens }) => {
  const { container } = render(<AppNotAccessible embedded={embedded} />)

  expect(container.querySelectorAll('[data-app-loading]')).toHaveLength(startupScreens)
  expect(screen.queryByRole('heading')).not.toBeInTheDocument()
  expect(await screen.findByRole('heading')).toBeInTheDocument()
})

it('keeps an embedded error language and its portaled menus local to the dialog', async () => {
  const user = userEvent.setup()
  render(
    <AppNotAccessible
      embedded
      initialLocale="ar-TN"
      initialResources={{
        'en-US': { share: enShare, common: enCommon, login: enLogin },
        'ar-TN': { share: arShare, common: arCommon, login: arLogin },
      }}
    />,
  )
  const heading = await screen.findByRole('heading', { name: arShare['appNotAccessible.title'] })
  expect(heading.closest('[dir]')).toHaveAttribute('dir', 'rtl')
  await user.click(screen.getByRole('button', { name: 'العربية (تونس)' }))
  expect(screen.getByRole('menu')).toHaveAttribute('dir', 'rtl')
  await user.keyboard('{Escape}')
  await user.click(screen.getByRole('button', { name: arCommon['theme.label'] }))
  expect(screen.getByRole('menu')).toHaveAttribute('dir', 'rtl')
  expect(document.documentElement.lang).toBe('zh-Hans')
  expect(document.documentElement.dir).toBe('ltr')
})

it.each([
  '/environment/workflow/app?conversation=123&name=%E6%B5%8B%E8%AF%95',
  '/agents/app/access',
  '/form/test-token',
])('keeps the current access address %s as the sign-in return target', async (path) => {
  window.history.replaceState({}, '', path)
  render(<AppNotAccessible />)
  const link = await screen.findByRole('link', { name: enLogin.signBtn })
  const destination = new URL(link.getAttribute('href')!, window.location.origin)
  expect(destination.pathname).toBe('/signin')
  expect(destination.searchParams.get('redirect_url')).toBe(path)
})

it('returns after sign-in to the query the page has set, not the one it was opened with', async () => {
  let changePage!: (value: string) => Promise<URLSearchParams>
  let closeSettings!: (value: null) => Promise<URLSearchParams>
  function AppLogs() {
    const [page, setPage] = useQueryState('page')
    const [settings, setSettings] = useQueryState('settings')
    changePage = setPage
    closeSettings = setSettings
    return <output>{`${page} ${settings}`}</output>
  }
  const { wrapper } = createBrowserRouterWrapper('/app/app-1/logs?settings=members')
  renderWithoutRouter(
    <>
      <AppLogs />
      <AppNotAccessible />
    </>,
    { wrapper },
  )
  const link = await screen.findByRole('link', { name: enLogin.signBtn })
  const returnTarget = () =>
    new URL(link.getAttribute('href')!, window.location.origin).searchParams.get('redirect_url')
  expect(returnTarget()).toBe('/app/app-1/logs?settings=members')

  await act(async () => {
    await Promise.all([changePage('3'), closeSettings(null)])
  })

  await waitFor(() => expect(returnTarget()).toBe('/app/app-1/logs?page=3'))
})

it.each([
  [['zh-TW'], 'zh-Hant'],
  [['zh-SG'], 'zh-Hans'],
  [['xx-XX', 'ja-JP'], 'ja-JP'],
  [['xx-XX'], 'en-US'],
  [['*', 'not_a_locale'], 'en-US'],
])('matches supported browser preferences %j', (languages, expected) => {
  expect(getBrowserLocale(languages)).toBe(expected)
})
