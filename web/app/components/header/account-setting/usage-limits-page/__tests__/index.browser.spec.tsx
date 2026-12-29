import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { hold, setupFakeApi } from '@/test/fake-api'
import UsageLimitsPage from '../index'

const workspace = {
  id: TEST_WORKSPACE_ID,
  name: 'Studio',
  role: 'owner',
  plan: 'sandbox',
  credits: 0,
  max_active_requests: 5,
} as const

const fake = setupFakeApi(() => {
  let limit: number = workspace.max_active_requests
  return {
    console: {
      workspaces: {
        current: {
          summary: { get: () => ({ ...workspace, max_active_requests: limit }) },
          settings: {
            post: ({ body }) => {
              limit = body.max_active_requests
              return { result: 'success', tenant: { id: workspace.id, max_active_requests: limit } }
            },
          },
        },
      },
    },
  }
})

it('keeps keyboard focus on Save while pending and after the saved limit disables it', async () => {
  const pending = hold(fake.console.workspaces.current.settings.post)
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({ currentWorkspace: null })
  onTestFinished(() => queryClient.clear())
  const screen = await render(
    <Providers>
      <UsageLimitsPage />
    </Providers>,
  )
  const input = screen.getByRole('spinbutton', {
    name: 'common.usageLimits.maxActiveRequests.label',
  })
  const button = screen.getByRole('button', { name: 'common.operation.save' })

  await expect.element(input).toHaveValue(5)
  await input.fill('12')
  await userEvent.tab()
  await expect.element(button).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  expect(await pending.arrived).toEqual({ body: { max_active_requests: 12 } })
  await expect.element(input).toHaveAttribute('readonly')
  await expect.element(button).toHaveFocus()
  pending.release()
  await expect.element(input).not.toHaveAttribute('readonly')
  await expect.element(input).toHaveValue(12)
  await expect.element(button).toHaveFocus()
  await expect.element(button).toHaveAttribute('aria-disabled', 'true')
})
