import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, installFakeApi } from '@/test/fake-api'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import InstallBundle from '../index'

async function renderBundle(marketplaceOnly = false) {
  const fake = installFakeApi({
    console: {
      workspaces: {
        current: {
          plugin: {
            permission: {
              fetch: {
                get: () => ({ install_permission: 'everyone', debug_permission: 'everyone' }),
              },
            },
            tasks: { get: () => ({ tasks: [] }) },
            upload: {
              github: {
                post: () => {
                  throw apiError({ status: 403, message: 'Forbidden' })
                },
              },
            },
          },
        },
      },
    },
  })
  onTestFinished(fake)
  const { wrapper: Providers } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['plugin.install'],
    systemFeatures: {
      deployment_edition: 'CLOUD',
      plugin_installation_permission: { restrict_to_marketplace_only: marketplaceOnly },
    },
    features: { plugin_github_install_enabled: false },
  })
  const { wrapper: UrlProvider, onUrlUpdate } = createNuqsTestWrapper()
  await render(
    <Providers>
      <UrlProvider>
        <InstallBundle
          fromDSLPayload={[
            {
              type: 'github',
              value: { repo: 'test/plugin', version: 'v1', package: 'test.difypkg' },
            },
          ]}
          onClose={() => {}}
        />
      </UrlProvider>
    </Providers>,
  )
  return { onUrlUpdate, upload: fake.console.workspaces.current.plugin.upload.github.post }
}

const upgrade = page.getByRole('button', { name: 'billing.upgradeBtn.encourageShort' })

it('offers pricing for a restricted GitHub dependency without uploading it', async () => {
  const { onUrlUpdate, upload } = await renderBundle()
  await expect.element(page.getByText('test/plugin')).toBeVisible()
  await expect
    .element(page.getByRole('button', { name: 'plugin.installModal.install' }))
    .toBeDisabled()
  await upgrade.click()
  await expect.poll(() => onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')
  expect(upload).not.toHaveBeenCalled()
})

it('shows the policy restriction without offering an upgrade in a Marketplace-only workspace', async () => {
  const { upload } = await renderBundle(true)
  await expect.element(page.getByText('plugin.installModal.installWarning')).toBeVisible()
  await expect.element(upgrade).not.toBeInTheDocument()
  expect(upload).not.toHaveBeenCalled()
})
