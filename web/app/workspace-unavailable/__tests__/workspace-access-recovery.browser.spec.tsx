import { focusManager } from '@tanstack/react-query'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import AccountSection from '@/app/components/main-nav/components/account-section'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { returnToConsole } from '../return-to-console'
import { WorkspaceAccessRecovery } from '../workspace-access-recovery'
import { WorkspaceRecoveryPreferences } from '../workspace-recovery-preferences'

// boundary: The current document must unload for workspace navigation, which would stop this browser test.
vi.mock(import('../return-to-console'), () => ({ returnToConsole: vi.fn() }))

const destinationId = '0b9c1e4a-6d2f-4a8b-9c3e-5f7a1b2c3d4f'
const disabledId = '2bc03918-a335-43e3-9f16-102f37b887a5'
const switchError = 'This workspace could not be opened.'
const createError = 'This workspace could not be created.'
const currentWorkspace = {
  id: TEST_WORKSPACE_ID,
  name: 'Growth Team',
  plan: 'team',
  current: false,
  member_status: 'disabled',
} as const
const profileFixture = {
  id: 'user-1',
  name: 'Recovery User',
  email: 'recovery@example.com',
  avatar_url: null,
  is_password_set: false,
  current_workspace_id: currentWorkspace.id,
  current_workspace_name: currentWorkspace.name,
  current_workspace_member_status: 'disabled',
} as const
const availableWorkspace = {
  id: destinationId,
  name: 'Solar Studio',
  plan: 'team',
  current: false,
  member_status: 'active',
} as const
const fake = setupFakeApi(() => ({
  console: {
    account: { profile: { get: () => profileFixture } },
    workspaces: {
      get: () => ({
        workspaces: [
          availableWorkspace,
          { id: disabledId, name: 'Inactive Studio', current: false, member_status: 'disabled' },
          currentWorkspace,
        ],
      }),
      post: () => {
        throw apiError({ status: 503, message: createError })
      },
      switch: {
        post: () => {
          throw apiError({ status: 409, message: switchError })
        },
      },
    },
  },
}))

beforeEach(() => vi.mocked(returnToConsole).mockClear())

async function renderWorkspaceRecovery({ hasWorkspace = true } = {}) {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    accountProfile: {
      current_workspace_id: hasWorkspace ? currentWorkspace.id : null,
      current_workspace_name: hasWorkspace ? currentWorkspace.name : null,
      current_workspace_member_status: hasWorkspace ? 'disabled' : null,
    },
  })
  onTestFinished(() => queryClient.clear())
  await render(
    <Providers>
      <WorkspaceAccessRecovery />
    </Providers>,
  )
}

// spec: workspace-lifecycle/disabled-current-workspace-opens-available-alternatives-after-sign-in
it('opens the available workspace choices and lets the user retry a failed switch', async () => {
  await renderWorkspaceRecovery()
  const trigger = page.getByRole('combobox', {
    name: 'navigation.workspaceUnavailable.switchWorkspace',
  })
  await expect
    .element(page.getByRole('heading', { name: 'navigation.workspaceUnavailable.planLimitTitle' }))
    .toBeVisible()
  await expect
    .element(page.getByText('navigation.workspaceUnavailable.planLimitHelp'))
    .toBeVisible()
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'true')

  const current = page.getByRole('option', { name: /Growth Team/ })
  const destination = page.getByRole('option', { name: /Solar Studio/ })
  await expect.element(current).toBeDisabled()
  await expect.element(current).toHaveAttribute('aria-selected', 'true')
  await expect.element(page.getByRole('option', { name: /Inactive Studio/ })).toBeDisabled()
  await expect.element(destination).toBeEnabled()
  expect(fake.console.workspaces.switch.post).not.toHaveBeenCalled()

  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
  await expect.element(trigger).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await destination.click()
  await expect.element(page.getByRole('alert')).toHaveTextContent(switchError)
  await expect
    .poll(() => fake.console.workspaces.switch.post)
    .toHaveBeenCalledExactlyOnceWith({ body: { tenant_id: destinationId } })

  await trigger.click()
  await expect.element(current).toHaveAttribute('aria-selected', 'true')
  await destination.click()
  await expect.poll(() => fake.console.workspaces.switch.post).toHaveBeenCalledTimes(2)
  await expect.element(page.getByRole('alert')).toHaveTextContent(switchError)
})

it('submits the trimmed workspace name and keeps the draft after a failed creation', async () => {
  fake.console.workspaces.get.mockResolvedValue({
    workspaces: [
      currentWorkspace,
      { id: disabledId, name: 'Inactive Studio', current: false, member_status: 'disabled' },
    ],
  })
  await renderWorkspaceRecovery()

  const trigger = page.getByRole('button', {
    name: 'navigation.workspaceUnavailable.switchWorkspace',
  })
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
  await trigger.click()
  await expect.element(page.getByRole('menuitemradio', { name: /Growth Team/ })).toBeDisabled()
  const createItem = page.getByRole('menuitem', {
    name: 'navigation.workspaceUnavailable.createWorkspace',
  })
  await createItem.click()

  const dialog = page.getByRole('dialog', {
    name: 'navigation.workspaceUnavailable.createWorkspaceTitle',
  })
  await expect.element(dialog).toBeVisible()
  await expect.element(page.getByRole('menu')).not.toBeInTheDocument()
  const name = dialog.getByRole('textbox', {
    name: 'navigation.workspaceUnavailable.workspaceName',
  })
  const submit = dialog.getByRole('button', {
    name: 'navigation.workspaceUnavailable.createWorkspace',
  })
  await submit.click()
  await expect.element(name).toBeInvalid()
  await expect.element(dialog.getByText(/^common\.errorMsg\.fieldRequired:/)).toBeVisible()
  expect(fake.console.workspaces.post).not.toHaveBeenCalled()
  await name.fill(' New workspace ')
  await userEvent.keyboard('{Enter}')
  await expect.element(dialog.getByRole('alert')).toHaveTextContent(createError)
  await expect.element(name).toHaveValue(' New workspace ')
  expect(fake.console.workspaces.post).toHaveBeenCalledExactlyOnceWith({
    body: { name: 'New workspace' },
  })
  expect(fake.console.workspaces.switch.post).not.toHaveBeenCalled()
  await dialog.getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(trigger).toHaveFocus()

  await trigger.click()
  await createItem.click()
  await expect.element(name).toHaveValue('')
  await dialog.getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
})

it('allows workspace creation when the account has no listed workspaces', async () => {
  fake.console.workspaces.get.mockResolvedValue({ workspaces: [] })
  await renderWorkspaceRecovery({ hasWorkspace: false })

  const trigger = page.getByRole('button', {
    name: 'navigation.workspaceUnavailable.switchWorkspace',
  })
  await trigger.click()
  const createItem = page.getByRole('menuitem', {
    name: 'navigation.workspaceUnavailable.createWorkspace',
  })
  await createItem.click()
  await expect
    .element(
      page.getByRole('dialog', { name: 'navigation.workspaceUnavailable.createWorkspaceTitle' }),
    )
    .toBeVisible()
})

// spec: workspace-lifecycle/restored-current-workspace-returns-from-recovery
it('returns to Console when the current seat is restored while the browser is away', async () => {
  await renderWorkspaceRecovery()
  await expect.element(page.getByRole('combobox')).toBeEnabled()
  onTestFinished(() => focusManager.setFocused(undefined))

  fake.console.account.profile.get.mockResolvedValue({
    ...profileFixture,
    current_workspace_member_status: 'active',
  })
  focusManager.setFocused(false)
  focusManager.setFocused(true)

  await expect.poll(() => returnToConsole).toHaveBeenCalledOnce()
  expect(fake.console.account.profile.get).toHaveBeenCalledOnce()
  await expect.element(page.getByRole('combobox')).not.toBeInTheDocument()
})

async function submitWorkspaceAfterConflict() {
  fake.console.workspaces.get.mockResolvedValueOnce({ workspaces: [currentWorkspace] })
  fake.console.workspaces.post.mockRejectedValueOnce(
    apiError({
      status: 409,
      code: 'active_workspace_already_exists',
      message: 'This account already has an active workspace.',
    }),
  )
  await renderWorkspaceRecovery()
  await page
    .getByRole('button', { name: 'navigation.workspaceUnavailable.switchWorkspace' })
    .click()
  await page
    .getByRole('menuitem', { name: 'navigation.workspaceUnavailable.createWorkspace' })
    .click()
  const dialog = page.getByRole('dialog', {
    name: 'navigation.workspaceUnavailable.createWorkspaceTitle',
  })
  await dialog
    .getByRole('textbox', { name: 'navigation.workspaceUnavailable.workspaceName' })
    .fill('New workspace')
  await dialog
    .getByRole('button', { name: 'navigation.workspaceUnavailable.createWorkspace' })
    .click()
}

// spec: workspace-lifecycle/recovery-refreshes-choices-when-a-usable-workspace-already-exists
it('opens the current workspace when a concurrent creation has made it active', async () => {
  fake.console.account.profile.get.mockResolvedValue({
    ...profileFixture,
    current_workspace_id: destinationId,
    current_workspace_member_status: 'active',
  })

  await submitWorkspaceAfterConflict()

  await expect.poll(() => returnToConsole).toHaveBeenCalledOnce()
  expect(fake.console.workspaces.post).toHaveBeenCalledOnce()
  expect(fake.console.account.profile.get).toHaveBeenCalledOnce()
  expect(fake.console.workspaces.switch.post).not.toHaveBeenCalled()
})

// spec: workspace-lifecycle/recovery-refreshes-choices-when-a-usable-workspace-already-exists
it('lets the member choose an available workspace when the current seat is still disabled', async () => {
  await submitWorkspaceAfterConflict()

  const trigger = page.getByRole('combobox', {
    name: 'navigation.workspaceUnavailable.switchWorkspace',
  })
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
  await userEvent.keyboard('{Enter}')
  await expect.element(page.getByRole('option', { name: /Solar Studio/ })).toBeEnabled()
  expect(fake.console.account.profile.get).toHaveBeenCalledOnce()
  expect(fake.console.workspaces.switch.post).not.toHaveBeenCalled()
  expect(returnToConsole).not.toHaveBeenCalled()
})

// spec: workspace-lifecycle/save-preferences-with-a-disabled-seat
it('offers account preferences and saves appearance without fetching workspace settings', async () => {
  let profile = {
    id: 'user-1',
    name: 'Recovery User',
    email: 'recovery@example.com',
    avatar_url: null,
    is_password_set: false,
    current_workspace_id: currentWorkspace.id,
    current_workspace_member_status: 'disabled' as const,
    interface_theme: 'light',
  }
  const account = fake.use({
    console: {
      account: {
        profile: {
          get: () => profile,
          patch: ({ body }) => {
            profile = { ...profile, ...body }
            return profile
          },
        },
      },
    },
  }).console.account
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({ accountProfile: profile })
  const { wrapper: UrlState } = createNuqsTestWrapper({
    searchParams: '?settings=billing',
    hasMemory: true,
  })
  const { NavigationProvider } = createTestNavigation({ url: '/workspace-unavailable' })
  onTestFinished(() => queryClient.clear())
  await render(
    <NavigationProvider>
      <Providers>
        <UrlState>
          <AccountSection preferencesOnly />
          <WorkspaceRecoveryPreferences />
        </UrlState>
      </Providers>
    </NavigationProvider>,
  )

  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  await page.getByRole('button', { name: /accountSettings\.account\.account/ }).click()
  await expect
    .element(page.getByRole('menuitem', { name: 'accountSettings.account.account' }))
    .not.toBeInTheDocument()
  await page.getByRole('menuitem', { name: 'navigation.settings.preferences' }).click()
  const dialog = page.getByRole('dialog', { name: 'navigation.settings.preferences' })
  await dialog.getByRole('combobox', { name: 'common.theme.label' }).click()
  await page.getByRole('option', { name: 'common.theme.dark' }).click()
  await expect
    .poll(() => account.profile.patch)
    .toHaveBeenCalledExactlyOnceWith({
      body: { interface_theme: 'dark' },
    })
  await expect.element(dialog).toBeVisible()
})
