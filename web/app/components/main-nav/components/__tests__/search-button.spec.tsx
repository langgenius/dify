import { render, screen } from '@testing-library/react'
import { getHotkeyPlatform } from '@/app/hotkey-platform'
import { HotkeysProvider } from '@/app/hotkeys-provider'
import { MainNavSearchButton } from '../search-button'

describe('MainNavSearchButton', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  function renderSearchButton(platform: string, userAgent: string | null) {
    vi.spyOn(window.navigator, 'platform', 'get').mockReturnValue(platform)
    render(
      <HotkeysProvider platform={getHotkeyPlatform(userAgent)}>
        <MainNavSearchButton />
      </HotkeysProvider>,
    )
    return screen.getByRole('button', { name: 'app.gotoAnything.searchTitle' })
  }

  it.each([
    {
      platform: 'MacIntel',
      userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)',
      shortcut: 'Meta+K',
      label: '⌘K',
    },
    {
      platform: 'Win32',
      userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
      shortcut: 'Control+K',
      label: 'CtrlK',
    },
  ])(
    'shows $label with aria-keyshortcuts $shortcut on $platform',
    ({ platform, userAgent, shortcut, label }) => {
      const button = renderSearchButton(platform, userAgent)

      expect(button.textContent).toBe(label)
      expect(button).toHaveAttribute('aria-keyshortcuts', shortcut)
    },
  )

  it.each([
    { platform: 'MacIntel', label: '⌘K' },
    { platform: 'Win32', label: 'CtrlK' },
  ])(
    'shows $label without aria-keyshortcuts on $platform when the user agent is unknown',
    ({ platform, label }) => {
      const button = renderSearchButton(platform, null)

      expect(button.textContent).toBe(label)
      expect(button).not.toHaveAttribute('aria-keyshortcuts')
    },
  )
})
