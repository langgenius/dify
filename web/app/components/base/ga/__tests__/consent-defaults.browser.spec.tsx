import { afterEach, describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { GoogleConsentDefaults } from '../index'

type ConsentWindow = Window & {
  dataLayer?: unknown[]
  gtag?: (...args: unknown[]) => void
}

describe('GoogleConsentDefaults inline Script execution (browser)', () => {
  afterEach(() => {
    const win = window as ConsentWindow
    delete win.dataLayer
    delete win.gtag
    document.head
      .querySelectorAll('script#google-consent-defaults')
      .forEach((node) => node.remove())
  })

  it('executes the inline consent bootstrap script in a real browser', async () => {
    await render(<GoogleConsentDefaults nonce="browser-csp-nonce" />)

    const win = window as ConsentWindow
    expect(typeof win.gtag).toBe('function')
    expect(Array.isArray(win.dataLayer)).toBe(true)
    expect(win.dataLayer).toHaveLength(1)
    expect(Array.from(win.dataLayer?.[0] as ArrayLike<unknown>)).toEqual([
      'consent',
      'default',
      {
        ad_storage: 'denied',
        ad_user_data: 'denied',
        ad_personalization: 'denied',
        analytics_storage: 'denied',
      },
    ])
  })
})
