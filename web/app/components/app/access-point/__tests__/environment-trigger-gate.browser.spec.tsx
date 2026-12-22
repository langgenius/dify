import type { EnvironmentTrigger } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { TEST_APP_ID } from '@/test/console/ids'
import { seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createTestQueryClient } from '@/test/query-client'
import { EnvironmentTriggerCard } from '../deployed-environment-access-points/environment-trigger-card'

const params = { app_id: TEST_APP_ID, environment_id: 'staging' }
const masterName = 'navigation.settings.trigger'
const disabledLabel = 'appOverview.overview.status.disable'
const servingLabel = 'agentV2.agentDetail.access.status.inService'
const pausedLabel = 'deployments.studio.suspended'
let enabled: boolean
let triggers: EnvironmentTrigger[]

const fake = setupFakeApi({
  console: {
    workspaces: { current: { triggers: { get: () => [] } } },
    enterprise: {
      appDeploy: {
        accessService: {
          listEnvironmentTriggers: () => ({ enabled, data: triggers }),
          updateEnvironmentTrigger: ({ body }) => {
            enabled = body.enabled
            return { enabled }
          },
          updateEnvironmentTriggerNode: ({ params: { node_id }, body }) => {
            triggers = triggers.map((trigger) =>
              trigger.node_id === node_id ? { ...trigger, status: body.status } : trigger,
            )
            return {}
          },
        },
      },
    },
  },
})
const access = () => fake.console.enterprise.appDeploy.accessService

beforeEach(async () => {
  await page.viewport(1000, 720)
  enabled = true
  triggers = [
    {
      node_id: 'hook',
      title: 'Order webhook',
      trigger_type: 'trigger-webhook',
      status: 'enabled',
      native_enabled: false,
      webhook_url: 'https://staging.trigger.test/environment/trigger/webhook/abcdef',
    },
    {
      node_id: 'schedule',
      title: 'Nightly',
      trigger_type: 'trigger-schedule',
      status: 'disabled',
      native_enabled: true,
    },
  ]
})

async function renderCard({ paused = false, canManageAccessPoint = true } = {}) {
  const queryClient = createTestQueryClient()
  seedSystemFeatures(queryClient, { deployment_edition: 'ENTERPRISE' })
  return render(
    <QueryClientTestProvider queryClient={queryClient}>
      <EnvironmentTriggerCard
        appId={TEST_APP_ID}
        environmentId={params.environment_id}
        environmentName="Staging"
        canManageAccessPoint={canManageAccessPoint}
        paused={paused}
      />
    </QueryClientTestProvider>,
  )
}

const countLabel = (count: number) =>
  `deployments.studio.accessPoint.triggerEnabledCount:{"enabled":${count},"total":2}`

it('gates effective status and counts without overwriting node choices, and restores them after reopening', async () => {
  const screen = await renderCard()
  const master = screen.getByRole('switch', { name: masterName })
  const webhook = screen.getByRole('switch', { name: 'Order webhook' })
  const nightly = screen.getByRole('switch', { name: 'Nightly' })
  await expect.element(master).toBeChecked()
  // Environment selections, not native workflow status, own the node switches.
  await expect.element(webhook).toBeChecked()
  await expect.element(nightly).not.toBeChecked()
  await expect.element(screen.getByText(countLabel(1))).toBeVisible()

  await master.click()
  await expect.element(master).not.toBeChecked()
  await expect.element(screen.getByText(countLabel(0))).toBeVisible()
  await expect.element(webhook).toBeChecked()
  await expect.element(nightly).not.toBeChecked()
  await expect.element(screen.getByText(disabledLabel).nth(2)).toBeVisible()
  await expect
    .poll(() => access().updateEnvironmentTrigger)
    .toHaveBeenCalledExactlyOnceWith({ params, body: { enabled: false } })
  await expect.element(master).not.toHaveAttribute('aria-busy', 'true')
  expect(access().updateEnvironmentTriggerNode).not.toHaveBeenCalled()

  // A fresh query client reads the persisted gate rather than a local default.
  await screen.unmount()
  const reopened = await renderCard()
  const reopenedMaster = reopened.getByRole('switch', { name: masterName })
  await expect.element(reopenedMaster).not.toBeChecked()
  await expect.element(reopened.getByRole('switch', { name: 'Order webhook' })).toBeChecked()
  await reopenedMaster.click()
  await expect.element(reopened.getByText(countLabel(1))).toBeVisible()
  await expect.element(reopened.getByText(servingLabel).nth(1)).toBeVisible()
  await expect.element(reopened.getByRole('switch', { name: 'Nightly' })).not.toBeChecked()
  await expect
    .poll(() => access().updateEnvironmentTrigger)
    .toHaveBeenLastCalledWith({ params, body: { enabled: true } })
})

it('saves a node choice while the gate is off without making it effective', async () => {
  enabled = false
  const screen = await renderCard()
  const nightly = screen.getByRole('switch', { name: 'Nightly' })
  await expect.element(nightly).not.toBeChecked()
  await nightly.click()
  await expect
    .poll(() => access().updateEnvironmentTriggerNode)
    .toHaveBeenCalledExactlyOnceWith({
      params: { ...params, node_id: 'schedule' },
      body: { status: 'enabled' },
    })
  await expect.element(nightly).toBeChecked()
  await expect.element(screen.getByText(countLabel(0))).toBeVisible()
  await expect.element(screen.getByText(disabledLabel).nth(2)).toBeVisible()
  expect(access().updateEnvironmentTrigger).not.toHaveBeenCalled()

  await screen.getByRole('switch', { name: masterName }).click()
  await expect.element(screen.getByText(countLabel(2))).toBeVisible()
  await expect.element(nightly).toBeChecked()
})

it('keeps pause distinct from disabling, including when the gate is turned back on', async () => {
  const screen = await renderCard({ paused: true })
  const master = screen.getByRole('switch', { name: masterName })
  await expect.element(screen.getByText(pausedLabel).nth(1)).toBeVisible()
  await expect.element(screen.getByText(countLabel(1))).toBeVisible()
  await expect.element(screen.getByRole('switch', { name: 'Order webhook' })).toBeChecked()
  await master.click()
  await expect.element(screen.getByText(countLabel(0))).toBeVisible()
  await expect.element(screen.getByText(pausedLabel)).not.toBeInTheDocument()
  await expect.element(screen.getByText(disabledLabel).nth(2)).toBeVisible()
  await expect.element(master).not.toHaveAttribute('aria-busy', 'true')

  await master.click()
  await expect.element(screen.getByText(pausedLabel).nth(1)).toBeVisible()
  await expect.element(screen.getByRole('switch', { name: 'Nightly' })).not.toBeChecked()
})

it('does not allow viewers to change either the environment gate or the node choices', async () => {
  const screen = await renderCard({ canManageAccessPoint: false })
  await expect.element(screen.getByRole('switch', { name: masterName })).toBeDisabled()
  await expect.element(screen.getByRole('switch', { name: 'Order webhook' })).toBeDisabled()
  await expect.element(screen.getByRole('switch', { name: 'Nightly' })).toBeDisabled()
  expect(access().updateEnvironmentTrigger).not.toHaveBeenCalled()
  expect(access().updateEnvironmentTriggerNode).not.toHaveBeenCalled()
})

it('restores the server gate and effective status after a rejected toggle', async () => {
  const screen = await renderCard()
  const master = screen.getByRole('switch', { name: masterName })
  await expect.element(master).toBeChecked()
  const pending = hold(access().updateEnvironmentTrigger)
  await master.click()
  await pending.arrived
  await expect.element(screen.getByText(countLabel(0))).toBeVisible()
  pending.reject(apiError({ status: 500, message: 'Could not update trigger gate' }))

  await expect.element(master).toBeChecked()
  await expect.element(screen.getByText(countLabel(1))).toBeVisible()
  await expect.element(screen.getByRole('switch', { name: 'Order webhook' })).toBeChecked()
  await expect.element(screen.getByText(servingLabel).nth(1)).toBeVisible()
})
