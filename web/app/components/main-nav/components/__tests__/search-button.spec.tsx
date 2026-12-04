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

  function renderSearchButtonSSR(platform: string, userAgent: string | null) {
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
    return { app, container, getSearchButton }
  }

  async function expectCleanHydration(
    app: React.ReactElement,
    container: HTMLElement,
    getSearchButton: () => HTMLElement,
    label: string,
  ) {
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
  }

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
  ])(
    'hydrates $userAgent on $platform with aria-keyshortcuts $shortcut without a mismatch',
    async ({ platform, userAgent, initialLabel, shortcut, label }) => {
      const { app, container, getSearchButton } = renderSearchButtonSSR(platform, userAgent)

      expect(getSearchButton().textContent).toBe(initialLabel)
      expect(getSearchButton()).toHaveAttribute('aria-keyshortcuts', shortcut)

      await expectCleanHydration(app, container, getSearchButton, label)
    },
  )

  it.each([
    {
      platform: 'MacIntel',
      label: '⌘K',
    },
    {
      platform: 'Win32',
      label: 'CtrlK',
    },
  ])(
    'hydrates missing userAgent on $platform without aria-keyshortcuts or mismatch',
    async ({ platform, label }) => {
      const { app, container, getSearchButton } = renderSearchButtonSSR(platform, null)

      expect(getSearchButton().textContent).toBe('CtrlK')
      expect(getSearchButton()).not.toHaveAttribute('aria-keyshortcuts')

      await expectCleanHydration(app, container, getSearchButton, label)
    },
  )
})
