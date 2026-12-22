import Cookies from 'js-cookie'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { I18nClientProvider } from '@/app/components/provider/i18n'
import { LOCALE_COOKIE_NAME } from '@/config'
import { setLocaleOnClient } from '@/i18n/client'
import { createZendeskRuntime } from '../runtime'
import { ZendeskScript } from '../script'

vi.unmock('react-i18next')

it('opens with the latest Dify locale and updates the existing widget on language changes', async () => {
  const { lang, dir } = document.documentElement
  const savedLocale = Cookies.get(LOCALE_COOKIE_NAME)

  const api = vi.fn()
  let sdk: typeof api | undefined
  const runtime = createZendeskRuntime(() => sdk)
  const scripts: HTMLScriptElement[] = []
  const appendChild = document.body.appendChild.bind(document.body)
  // boundary: stand in for the external Zendesk script download and SDK.
  using _appendChildSpy = vi.spyOn(document.body, 'appendChild').mockImplementation((node) => {
    if (!(node instanceof HTMLScriptElement) || node.id !== 'ze-snippet') return appendChild(node)
    scripts.push(node)
    return node
  })

  try {
    await render(
      <I18nClientProvider locale="en-US" resource={{ 'en-US': {}, 'zh-Hans': {}, 'ja-JP': {} }}>
        <button type="button" onClick={() => void setLocaleOnClient('zh-Hans')}>
          Chinese
        </button>
        <button type="button" onClick={() => void setLocaleOnClient('en-US')}>
          English
        </button>
        <button type="button" onClick={() => void setLocaleOnClient('ja-JP')}>
          Japanese
        </button>
        <button type="button" onClick={() => void runtime.open('CLOUD')}>
          Contact support
        </button>
        <ZendeskScript runtime={runtime} widgetKey="test-key" />
      </I18nClientProvider>,
    )

    expect(scripts).toHaveLength(0)

    await page.getByRole('button', { name: 'Contact support' }).click()
    await expect.poll(() => scripts.length).toBe(1)
    await page.getByRole('button', { name: 'Chinese' }).click()
    await expect.poll(() => document.documentElement.lang).toBe('zh-Hans')
    expect(api).not.toHaveBeenCalled()
    expect(scripts).toHaveLength(1)

    sdk = api
    scripts[0]!.dispatchEvent(new Event('load'))
    await expect.poll(() => api.mock.lastCall).toEqual(['messenger', 'open'])
    expect(api).toHaveBeenCalledWith('messenger:set', 'locale', 'zh-cn')

    await page.getByRole('button', { name: 'English' }).click()
    await expect.poll(() => api.mock.lastCall).toEqual(['messenger:set', 'locale', 'en-us'])

    await page.getByRole('button', { name: 'Japanese' }).click()
    await expect.poll(() => api.mock.lastCall).toEqual(['messenger:set', 'locale', 'ja'])
    expect(scripts).toHaveLength(1)
  } finally {
    document.documentElement.lang = lang
    document.documentElement.dir = dir
    if (savedLocale === undefined) Cookies.remove(LOCALE_COOKIE_NAME)
    else Cookies.set(LOCALE_COOKIE_NAME, savedLocale)
  }
})
