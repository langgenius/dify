import { act, waitFor, within } from '@testing-library/react'
import { hydrateRoot } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import { getHotkeyPlatform } from '@/app/hotkey-platform'
import { HotkeysProvider } from '@/app/hotkeys-provider'
import { MainNavSearchButton } from '../search-button'

describe('MainNavSearchButton', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it.each([
    {
      platform: 'MacIntel',
      userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)',
      initialLabel: '⌘K',
      shortcut: 'Meta+K',
      label: '⌘K',
    },
    {
      platform: 'Win32',
      userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
      initialLabel: 'CtrlK',
      shortcut: 'Control+K',
      label: 'CtrlK',
    },
    {
      platform: 'MacIntel',
      userAgent: null,
      initialLabel: 'CtrlK',
      shortcut: undefined,
      label: '⌘K',
    },
    {
      platform: 'Win32',
      userAgent: null,
      initialLabel: 'CtrlK',
      shortcut: undefined,
      label: 'CtrlK',
    },
  ])(
    'hydrates $userAgent on $platform without a mismatch',
    async ({ platform, userAgent, initialLabel, shortcut, label }) => {
      vi.spyOn(window.navigator, 'platform', 'get').mockReturnValue(platform)
      const app = (
        <HotkeysProvider platform={getHotkeyPlatform(userAgent)}>
          <MainNavSearchButton />
        </HotkeysProvider>
      )
      const container = document.createElement('div')
      container.innerHTML = renderToString(app)
      const getSearchButton = () =>
        within(container).getByRole('button', { name: 'app.gotoAnything.searchTitle' })

      expect(getSearchButton().textContent).toBe(initialLabel)
      if (shortcut) expect(getSearchButton()).toHaveAttribute('aria-keyshortcuts', shortcut)
      else expect(getSearchButton()).not.toHaveAttribute('aria-keyshortcuts')

      const onRecoverableError = vi.fn()
      const root = await act(async () =>
        hydrateRoot(container, app, {
          onRecoverableError,
        }),
      )

      try {
        await waitFor(() => expect(getSearchButton()).toHaveTextContent(label))
        expect(onRecoverableError).not.toHaveBeenCalled()
      } finally {
        act(() => root.unmount())
      }
    },
  )
})
