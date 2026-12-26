import type { WebAccountProfileResponse } from '@dify/contracts/api/web/types.gen'
import type { ComponentProps } from 'react'
import type { WebAppEntryState } from '../../webapp-entry'
import type { SiteInfo } from '@/models/share'
import type { WebAppAddress } from '@/service/webapp-address'
import { QueryClientProvider } from '@tanstack/react-query'
import { act, render as renderWithoutRouter, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { AppToaster } from '@/app/notifications/app-toaster'
import { ThemeProvider } from '@/features/theme/provider'
import { AccessMode } from '@/models/access-control'
import { startWebAppAccountSession } from '@/service/webapp-auth'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { createTestQueryClient } from '@/test/query-client'
import TextGenerationMenu from '../text-generation-menu'

const navigation = createTestNavigation({ url: '/test-path' })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const mockPathname = '/test-path'

const mockShareCode = 'test-share-code'
const webAppAddress: WebAppAddress = { kind: 'default', code: mockShareCode }
const authenticatedEntry: WebAppEntryState = {
  status: 'ready',
  account: 'authenticated',
  parameters: {
    account_login_enabled: true,
    console_web_url: '',
    allow_anonymous_end_user_auth: true,
    connection_revision: null,
    requires_end_user_connections: false,
    connection_requirements: [],
  },
  canRun: true,
  showSignIn: false,
}
let mockAccessMode: AccessMode = AccessMode.SPECIFIC_GROUPS_MEMBERS
let mockEntry: WebAppEntryState | null = null
vi.mock('../../webapp-entry', () => ({
  useWebAppEntry: () => mockEntry,
}))
vi.mock('@/context/web-app-context', () => ({
  useWebAppStore: (selector: (state: Record<string, unknown>) => unknown) => {
    const state = {
      webAppAccessMode: mockAccessMode,
      shareCode: mockShareCode,
    }
    return selector(state)
  },
}))

const mockWebAppLogout = vi.fn().mockResolvedValue(undefined)
vi.mock('@/service/webapp-auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/webapp-auth')>()),
  webAppLogout: (...args: unknown[]) => mockWebAppLogout(...args),
}))

vi.mock('@/service/webapp-address', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/webapp-address')>()),
  resolveWebAppAddress: () => webAppAddress,
}))

const profile: WebAccountProfileResponse = {
  email: 'joel@example.com',
  is_password_set: false,
  interface_language: 'en-US',
  interface_theme: 'system',
  timezone: 'UTC',
  name: 'Alice Chen',
  avatar: 'avatar-file-id',
  avatar_url: 'https://example.com/signed-avatar.png',
}
const queryClients: ReturnType<typeof createTestQueryClient>[] = []
function renderMenu(props: ComponentProps<typeof TextGenerationMenu> = {}, showToasts = false) {
  const queryClient = createTestQueryClient()
  queryClients.push(queryClient)
  return render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider defaultPreference="system">
        <TextGenerationMenu {...props} />
        {showToasts && <AppToaster />}
      </ThemeProvider>
    </QueryClientProvider>,
  )
}

describe('TextGenerationMenu', () => {
  const siteInfo: SiteInfo = { title: 'Test App', icon: '🚀', icon_type: 'emoji' }
  beforeEach(() => {
    window.localStorage.removeItem('theme')
    mockWebAppLogout.mockResolvedValue(undefined)
    mockAccessMode = AccessMode.SPECIFIC_GROUPS_MEMBERS
    mockEntry = null
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => Response.json(profile))
  })
  afterEach(() => {
    window.localStorage.removeItem('theme')
    for (const queryClient of queryClients.splice(0)) queryClient.clear()
    vi.restoreAllMocks()
  })

  it('exposes the selected theme and keeps the menu open when changing it', async () => {
    const user = userEvent.setup()
    renderMenu({ data: siteInfo })
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    expect(screen.getByRole('menuitemradio', { name: 'common.theme.system' })).toHaveAttribute(
      'aria-checked',
      'true',
    )
    await user.click(screen.getByRole('menuitemradio', { name: 'common.theme.light' }))
    expect(window.localStorage.getItem('theme')).toBe('light')
    expect(screen.getByRole('menuitemradio', { name: 'common.theme.light' })).toHaveAttribute(
      'aria-checked',
      'true',
    )
    expect(screen.getByRole('menu')).toBeInTheDocument()
  })

  it('omits the privacy policy link when privacy_policy is undefined', async () => {
    const user = userEvent.setup()
    renderMenu({ data: { ...siteInfo, privacy_policy: undefined } })
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    expect(
      screen.queryByRole('menuitem', { name: 'share.chat.privacyPolicyMiddle' }),
    ).not.toBeInTheDocument()
  })

  it('links to a configured privacy policy when provided', async () => {
    const user = userEvent.setup()
    const privacy_policy = 'https://example.com/privacy'
    renderMenu({ data: { ...siteInfo, privacy_policy } })
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    const link = screen.getByRole('menuitem', { name: 'share.chat.privacyPolicyMiddle' })
    expect(link).toHaveAttribute('href', privacy_policy)
    expect(link).toHaveAttribute('target', '_blank')
  })

  it('hides logout when requested', async () => {
    const user = userEvent.setup()
    renderMenu({ data: siteInfo, hideLogout: true })
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    expect(
      screen.queryByRole('menuitem', { name: 'common.userProfile.logout' }),
    ).not.toBeInTheDocument()
  })

  it('logs out of the current web app and redirects back to its sign-in route', async () => {
    const user = userEvent.setup()
    renderMenu({ data: siteInfo })
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    await user.click(screen.getByRole('menuitem', { name: 'common.userProfile.logout' }))
    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith(
        `/webapp-signin?redirect_url=${mockPathname}`,
      ),
    )
    expect(mockWebAppLogout).toHaveBeenCalledExactlyOnceWith(webAppAddress)
  })

  it.each([AccessMode.PUBLIC, AccessMode.EXTERNAL_MEMBERS])(
    'keeps logout hidden for legacy %s access without an account entry',
    async (accessMode) => {
      const user = userEvent.setup()
      mockAccessMode = accessMode

      renderMenu({ data: siteInfo })
      await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
      expect(
        screen.queryByRole('menuitem', { name: 'common.userProfile.logout' }),
      ).not.toBeInTheDocument()
    },
  )

  it('lets an authenticated personal account log out of a public app and reloads after logout', async () => {
    const user = userEvent.setup()
    mockAccessMode = AccessMode.PUBLIC
    mockEntry = authenticatedEntry
    const reload = vi.spyOn(window.location, 'reload').mockImplementation(() => {})
    let finishLogout!: () => void
    mockWebAppLogout.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finishLogout = resolve
        }),
    )

    renderMenu({ data: siteInfo })
    const accountMenu = await screen.findByRole('button', { name: profile.name })
    expect(accountMenu).toHaveTextContent(profile.name)
    expect(within(accountMenu).getByAltText('')).toHaveAttribute('src', profile.avatar_url)
    expect(within(accountMenu).getByText('A')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'common.operation.more' })).not.toBeInTheDocument()
    await user.click(accountMenu)
    await user.click(screen.getByRole('menuitem', { name: 'common.userProfile.logout' }))
    expect(mockWebAppLogout).toHaveBeenCalledExactlyOnceWith(webAppAddress)
    expect(reload).not.toHaveBeenCalled()

    finishLogout()
    await waitFor(() => expect(reload).toHaveBeenCalledOnce())
    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('honors hideLogout for an authenticated personal account', async () => {
    const user = userEvent.setup()
    mockAccessMode = AccessMode.PUBLIC
    mockEntry = authenticatedEntry

    renderMenu({ data: siteInfo, hideLogout: true })
    await user.click(await screen.findByRole('button', { name: profile.name }))
    expect(
      screen.queryByRole('menuitem', { name: 'common.userProfile.logout' }),
    ).not.toBeInTheDocument()
  })

  it('clears the previous profile while the next account is loading', async () => {
    mockEntry = authenticatedEntry
    let resolveNextProfile!: (response: Response) => void
    vi.mocked(fetch)
      .mockResolvedValueOnce(Response.json(profile))
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveNextProfile = resolve
          }),
      )
    renderMenu({ data: siteInfo })
    await screen.findByRole('button', { name: profile.name })

    act(() => startWebAppAccountSession())

    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
    expect(screen.queryByRole('button', { name: profile.name })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'common.operation.more' })).toBeEnabled()
    expect(screen.getByAltText('')).not.toHaveAttribute('src', profile.avatar_url)

    resolveNextProfile(
      Response.json({ ...profile, name: 'Bob Smith', avatar: null, avatar_url: null }),
    )
    const nextAccountMenu = await screen.findByRole('button', { name: 'Bob Smith' })
    expect(within(nextAccountMenu).getByText('B')).toBeInTheDocument()
  })

  it('reports a profile failure in a toast and keeps account actions available', async () => {
    const user = userEvent.setup()
    mockAccessMode = AccessMode.PUBLIC
    mockEntry = authenticatedEntry
    vi.mocked(fetch).mockResolvedValueOnce(
      Response.json({ code: 'unavailable', message: 'Profile unavailable' }, { status: 503 }),
    )
    renderMenu({ data: siteInfo }, true)

    expect(await screen.findByRole('dialog', { name: 'Profile unavailable' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    const menu = within(screen.getByRole('menu'))
    expect(menu.getByRole('menuitem', { name: 'common.userProfile.logout' })).toBeEnabled()
    expect(menu.queryByText('Profile unavailable')).not.toBeInTheDocument()
    expect(menu.queryByRole('menuitem', { name: 'common.operation.retry' })).not.toBeInTheDocument()
  })

  it('keeps the settings trigger for an anonymous personal account', async () => {
    const user = userEvent.setup()
    mockAccessMode = AccessMode.PUBLIC
    mockEntry = { ...authenticatedEntry, account: 'anonymous', showSignIn: true }

    renderMenu({ data: siteInfo })
    expect(screen.queryByRole('button', { name: profile.name })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    expect(
      screen.queryByRole('menuitem', { name: 'common.userProfile.logout' }),
    ).not.toBeInTheDocument()
    expect(fetch).not.toHaveBeenCalled()
  })

  it('opens app information from the menu and closes the real dialog', async () => {
    const user = userEvent.setup()
    renderMenu({ data: siteInfo })
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    await user.click(screen.getByRole('menuitem', { name: 'common.userProfile.about' }))
    const dialog = await screen.findByRole('dialog', { name: 'Test App' })
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })
})
