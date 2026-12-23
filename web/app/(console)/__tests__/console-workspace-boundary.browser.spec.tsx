import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleClient } from '@/service/console'
import { isErrorHandled } from '@/service/handled-error'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { ConsoleWorkspaceBoundary } from '../console-workspace-boundary'

const activeProfile = {
  id: 'user-1',
  name: 'Console Member',
  email: 'member@example.com',
  avatar_url: null,
  is_password_set: false,
  current_workspace_id: TEST_WORKSPACE_ID,
  current_workspace_member_status: 'active',
} as const
const fake = setupFakeApi(() => ({
  console: {
    account: { profile: { get: () => activeProfile } },
    workspaces: {
      current: {
        summary: {
          get: () => {
            throw apiError({
              status: 403,
              code: 'workspace_member_disabled',
              message: 'Your current workspace seat is disabled.',
            })
          },
        },
      },
    },
  },
}))

async function renderConsole() {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    accountProfile: activeProfile,
  })
  const { NavigationProvider, router } = createTestNavigation({ url: '/apps' })
  onTestFinished(() => queryClient.clear())
  await render(
    <NavigationProvider>
      <Providers>
        <ConsoleWorkspaceBoundary>
          <p>Console content</p>
        </ConsoleWorkspaceBoundary>
      </Providers>
    </NavigationProvider>,
  )
  await expect.element(page.getByText('Console content')).toBeVisible()
  return router
}

// spec: workspace-lifecycle/disabled-current-workspace-opens-recovery-in-an-existing-console-session
it('checks the current seat and opens recovery after Console access is rejected', async () => {
  const router = await renderConsole()
  fake.console.account.profile.get.mockResolvedValue({
    ...activeProfile,
    current_workspace_member_status: 'disabled',
  })

  const error: unknown = await consoleClient.workspaces.current.summary
    .get()
    .catch((error: unknown) => error)
  expect(error).toMatchObject({ code: 'workspace_member_disabled' })
  expect(isErrorHandled(error)).toBe(true)

  await expect.poll(() => router.replace).toHaveBeenCalledExactlyOnceWith('/workspace-unavailable')
  expect(fake.console.account.profile.get).toHaveBeenCalledOnce()
  await expect.element(page.getByText('Console content')).not.toBeInTheDocument()
})

it('stays in the Console when the refreshed profile still has an active seat', async () => {
  const router = await renderConsole()

  await expect(consoleClient.workspaces.current.summary.get()).rejects.toMatchObject({
    code: 'workspace_member_disabled',
  })

  await expect.poll(() => fake.console.account.profile.get).toHaveBeenCalledOnce()
  await expect.element(page.getByText('Console content')).toBeVisible()
  expect(router.replace).not.toHaveBeenCalled()
})

it('leaves other forbidden Console errors with their existing owners', async () => {
  const router = await renderConsole()
  fake.console.workspaces.current.summary.get.mockRejectedValue(
    apiError({ status: 403, code: 'forbidden', message: 'This action is forbidden.' }),
  )

  await expect(consoleClient.workspaces.current.summary.get()).rejects.toMatchObject({
    code: 'forbidden',
  })

  expect(fake.console.account.profile.get).not.toHaveBeenCalled()
  expect(router.replace).not.toHaveBeenCalled()
})
