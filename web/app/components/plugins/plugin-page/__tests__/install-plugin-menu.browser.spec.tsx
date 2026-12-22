import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryTestingAdapter } from '@/test/query-state-testing-adapter'
import InstallPluginMenu from '../install-plugin-menu'

async function renderMenu(options: ConsoleQueryTestOptions, marketplaceHref?: string) {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper(options)
  const onUrlUpdate = vi.fn()
  await render(
    <ConsoleProvider>
      <QueryTestingAdapter onUrlUpdate={onUrlUpdate}>
        <InstallPluginMenu marketplaceHref={marketplaceHref} />
      </QueryTestingAdapter>
    </ConsoleProvider>,
  )
  return onUrlUpdate
}

const trigger = page.getByRole('button', { name: 'plugin.installPlugin' })
const upgradeItem = (source: string) =>
  page.getByRole('menuitem', {
    name: `plugin.source.${source} billing.upgradeBtn.encourageShort`,
  })
const marketplaceHref = 'https://marketplace.dify.ai/plugins/tool'
const unavailable = {
  plugin_github_install_enabled: false,
  plugin_local_package_install_enabled: false,
}

// spec: plugin-management/cloud-offers-an-upgrade-for-unavailable-plugin-sources
it.each(['github', 'local'])('opens pricing from the restricted Cloud %s entry', async (source) => {
  const onUrlUpdate = await renderMenu({
    systemFeatures: { deployment_edition: 'CLOUD', enable_marketplace: true },
    features: unavailable,
  })
  const picker = vi.spyOn(HTMLInputElement.prototype, 'click')
  onTestFinished(() => picker.mockRestore())
  await trigger.click()
  await upgradeItem(source).click()
  await vi.waitFor(() => expect(onUrlUpdate).toHaveBeenCalled())
  expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')
  expect(onUrlUpdate.mock.lastCall?.[0].searchParams.has('settings')).toBe(false)
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  expect(picker).not.toHaveBeenCalled()
})

// spec: plugin-management/non-cloud-deployments-hide-unavailable-plugin-sources
it('offers only Marketplace when custom sources are unavailable outside Cloud', async () => {
  await renderMenu(
    {
      systemFeatures: { deployment_edition: 'ENTERPRISE', enable_marketplace: true },
      features: unavailable,
    },
    marketplaceHref,
  )
  await trigger.click()
  await expect.element(page.getByRole('menuitem')).toHaveAccessibleName('plugin.source.marketplace')
})

// spec: plugin-management/non-cloud-deployments-hide-unavailable-plugin-sources
it('hides the trigger when no installation source is available', async () => {
  await renderMenu({
    systemFeatures: { deployment_edition: 'COMMUNITY', enable_marketplace: false },
    features: unavailable,
  })
  await expect.element(trigger).not.toBeInTheDocument()
})

it('honors a system package restriction even when both workspace sources are enabled', async () => {
  const systemFeatures = {
    deployment_edition: 'CLOUD' as const,
    can_install_local_plugin_package: false,
  }
  await renderMenu({
    systemFeatures,
    features: { plugin_github_install_enabled: true, plugin_local_package_install_enabled: true },
  })
  await trigger.click()
  await expect.element(upgradeItem('github')).toBeVisible()
  await expect.element(upgradeItem('local')).toBeVisible()
})

it('keeps Marketplace-only policy ahead of Cloud upgrade offers', async () => {
  await renderMenu(
    {
      systemFeatures: {
        deployment_edition: 'CLOUD',
        enable_marketplace: true,
        plugin_installation_permission: { restrict_to_marketplace_only: true },
      },
      features: unavailable,
    },
    marketplaceHref,
  )
  await trigger.click()
  await expect.element(page.getByRole('menuitem')).toHaveAccessibleName('plugin.source.marketplace')
})
