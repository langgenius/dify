import type { consoleClient } from '@/service/console'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { IntegrationUtilityActions } from '@/app/components/integrations/sidebar-actions'
import { consoleQuery } from '@/service/console'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, installFakeApi } from '@/test/fake-api'
import { QueryTestingAdapter } from '@/test/query-state-testing-adapter'

type DebugKey = Awaited<ReturnType<typeof consoleClient.workspaces.current.plugin.debuggingKey.get>>

async function setup(
  debugKey: DebugKey | Promise<DebugKey>,
  options: ConsoleQueryTestOptions = { features: { plugin_debug_enabled: true } },
) {
  const fake = installFakeApi({
    console: {
      workspaces: {
        current: {
          plugin: {
            debuggingKey: { get: () => debugKey },
            permission: {
              fetch: {
                get: () => ({ install_permission: 'everyone', debug_permission: 'everyone' }),
              },
            },
          },
        },
      },
    },
  })
  onTestFinished(fake)
  const { wrapper: Providers } = createConsoleQueryWrapper({
    ...options,
    workspacePermissionKeys: options.workspacePermissionKeys ?? ['plugin.debug'],
    systemFeatures: { rbac_enabled: true, ...options.systemFeatures },
  })
  const onUrlUpdate = vi.fn()
  const screen = await render(
    <Providers>
      <QueryTestingAdapter onUrlUpdate={onUrlUpdate}>
        <IntegrationUtilityActions />
      </QueryTestingAdapter>
      <button type="button">After debug info</button>
    </Providers>,
  )
  return {
    screen,
    onUrlUpdate,
    getDebugKey: fake.console.workspaces.current.plugin.debuggingKey.get,
  }
}

const debugKey = {
  host: '127.0.0.1',
  port: 5001,
  key: '12345678abcdefghijklmnopqrst87654321',
}

// spec: plugin-management/cloud-offers-an-upgrade-for-unavailable-remote-debugging
it.each(['system', 'workspace', 'entitlement'])(
  'opens pricing without requesting a key when the Cloud %s flag denies debugging',
  async (denial) => {
    const queryClient = createConsoleQueryClient()
    const systemFeatures = {
      deployment_edition: 'CLOUD' as const,
      ...(denial === 'system' && { can_debug_plugin: false }),
    }
    const features = {
      ...createFeaturesFixture({ plugin_debug_enabled: denial !== 'entitlement' }),
      ...(denial === 'workspace' && { can_debug_plugin: false }),
    }
    queryClient.setQueryData(consoleQuery.features.get.queryKey(), features)
    const { screen, getDebugKey, onUrlUpdate } = await setup(debugKey, {
      systemFeatures,
      queryClient,
    })
    const trigger = screen.getByRole('button', { name: /plugin\.debugInfo\.title/ })
    await expect.element(trigger).toBeVisible()
    expect(getDebugKey).not.toHaveBeenCalled()
    await trigger.getByText('billing.upgradeBtn.encourageShort').click()
    await expect.poll(() => onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')
    await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
    expect(getDebugKey).not.toHaveBeenCalled()
  },
)

// spec: plugin-management/non-cloud-deployments-hide-unavailable-remote-debugging
it('preserves both Debugging and Upgrade in the accessible name on Cloud at mobile width', async () => {
  await page.viewport(390, 844)
  const { screen, getDebugKey } = await setup(debugKey, {
    systemFeatures: { deployment_edition: 'CLOUD' },
    features: { plugin_debug_enabled: false },
  })
  const trigger = screen.getByRole('button', {
    name: 'plugin.debugInfo.title billing.upgradeBtn.encourageShort',
  })
  await expect.element(trigger).toBeVisible()
  expect(getDebugKey).not.toHaveBeenCalled()
})

it('hides debugging outside Cloud when the system switch denies access', async () => {
  const systemFeatures = { deployment_edition: 'ENTERPRISE' as const, can_debug_plugin: false }
  const { screen, getDebugKey } = await setup(debugKey, {
    systemFeatures,
    features: { plugin_debug_enabled: true },
  })
  await userEvent.tab()
  await expect.element(screen.getByRole('button', { name: 'After debug info' })).toHaveFocus()
  await expect
    .element(screen.getByRole('button', { name: /plugin.debugInfo.title/ }))
    .not.toBeInTheDocument()
  expect(getDebugKey).not.toHaveBeenCalled()
})

it('requests the key once the popover opens and offers a retry when it fails', async () => {
  const pending = createDeferred<DebugKey>()
  const { screen, getDebugKey } = await setup(pending.promise)
  const trigger = screen.getByRole('button', { name: 'plugin.debugInfo.title' })
  await expect.element(trigger).toBeEnabled()
  expect(getDebugKey).not.toHaveBeenCalled()

  await trigger.click()
  const popup = screen.getByRole('dialog')
  await expect.element(popup.getByRole('status', { name: 'common.loading' })).toBeVisible()
  await expect.poll(() => getDebugKey).toHaveBeenCalledOnce()
  pending.reject(
    apiError({
      status: 503,
      code: 'DEBUG_KEY_UNAVAILABLE',
      message: 'Debug credentials unavailable',
    }),
  )
  await expect.element(popup.getByRole('alert')).toHaveTextContent('common.errorBoundary.title')

  getDebugKey.mockResolvedValue(debugKey)
  await popup.getByRole('button', { name: 'common.operation.retry' }).click()
  await expect
    .element(popup.getByRole('group', { name: 'Port' }))
    .toMatchTextContent('127.0.0.1:5001')
})

it('opens masked debug metadata from the keyboard and returns focus after dismissal', async () => {
  const { screen } = await setup(debugKey)
  const trigger = screen.getByRole('button', { name: 'plugin.debugInfo.title' })
  await expect.element(trigger).toBeEnabled()
  await userEvent.tab()
  await expect.element(trigger).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  const popup = screen.getByRole('dialog')
  await expect.element(popup).toBeVisible()
  await expect
    .element(popup.getByRole('group', { name: 'Port' }))
    .toMatchTextContent('127.0.0.1:5001')
  await expect
    .element(popup.getByRole('group', { name: 'Key' }))
    .toMatchTextContent('12345678********87654321')
  await expect
    .element(popup.getByText('12345678abcdefghijklmnopqrst87654321'))
    .not.toBeInTheDocument()
  await expect
    .element(popup.getByRole('link', { name: /^plugin\.debugInfo\.viewDocs\b/ }))
    .toHaveAttribute(
      'href',
      'https://docs.dify.ai/en/develop-plugin/features-and-specs/plugin-types/remote-debug-a-plugin',
    )
  await userEvent.keyboard('{Escape}')
  await expect.element(popup).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})
