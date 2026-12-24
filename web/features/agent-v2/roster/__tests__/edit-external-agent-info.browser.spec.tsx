import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
} from '@/test/console/external-agents'
import { apiError, installFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { createRosterFixture } from './external-roster-fixture'

vi.unmock('react-i18next')

it('retries a failed detail request from the Edit info dialog', async ({ onTestFinished }) => {
  const agent = createExternalAgentAsset()
  const api = installFakeApi({
    console: {
      externalAgents: {
        capabilities: { get: () => createExternalAgentCapabilities() },
        get: () => ({
          items: [agent],
          total: 1,
          enabled_count: 1,
          disabled_count: 0,
          page: 1,
          limit: 20,
        }),
        byAgentId: { get: () => createExternalAgentDetail({ asset: agent }) },
      },
      tags: { get: () => [] },
    },
  })
  const detail = api.console.externalAgents.byAgentId.get
  detail.mockImplementationOnce(() => {
    throw apiError({ status: 503, message: 'Service unavailable' })
  })
  const fixture = await createRosterFixture()
  const { NavigationProvider } = createTestNavigation({ url: '/agents?agent_type=external' })
  const rendered = await render(<NavigationProvider>{fixture.ui}</NavigationProvider>)
  onTestFinished(async () => {
    await rendered.unmount()
    fixture.queryClient.clear()
    await api()
  })

  const card = page.getByRole('listitem', { name: agent.name, exact: true })
  await card.hover()
  await card.getByRole('button', { name: `More actions for ${agent.name}` }).click()
  await page.getByRole('menuitem', { name: 'Edit info', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Edit info', exact: true })
  const error = dialog.getByRole('alert')
  await expect.element(error).toBeVisible()
  await error.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect
    .element(dialog.getByRole('textbox', { name: 'Name', exact: true }))
    .toHaveValue(agent.name)
  await expect.element(error).not.toBeInTheDocument()
  expect(detail).toHaveBeenCalledTimes(2)
})
