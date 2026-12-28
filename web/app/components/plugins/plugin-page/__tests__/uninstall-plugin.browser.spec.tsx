import type { ComponentProps } from 'react'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createInstalledPluginFixture } from '@/test/fixtures/plugin'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { PluginCategoryEnum, PluginSource } from '../../types'
import PluginsPanel from '../plugins-panel'

const createPlugin = (
  id: string,
  name: string,
  label: string,
  category: PluginCategoryEnum = PluginCategoryEnum.tool,
) => {
  const base = createInstalledPluginFixture({
    id,
    installation_id: id,
    plugin_id: `langgenius/${name}`,
    plugin_unique_identifier: `langgenius/${name}:1.0.0@test`,
    name,
    source: PluginSource.local,
  })
  return {
    ...base,
    declaration: {
      ...base.declaration,
      name,
      category,
      icon: 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==',
      label: { en_US: label },
      description: { en_US: `${label} description` },
    },
  }
}

let installedPlugins: ReturnType<typeof createPlugin>[] = []

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        plugin: {
          list: {
            installations: {
              ids: {
                post: () => ({ plugins: [] }),
              },
            },
            latestVersions: {
              post: () => ({ versions: {} }),
            },
          },
          byCategory: {
            list: {
              get: () => ({
                plugins: installedPlugins,
                builtin_tools: [],
                has_more: false,
              }),
            },
          },
          installedIds: {
            get: () => ({ plugin_ids: installedPlugins.map((plugin) => plugin.plugin_id) }),
          },
          uninstall: {
            post: ({ body }) => {
              installedPlugins = installedPlugins.filter(
                (plugin) => plugin.installation_id !== body.plugin_installation_id,
              )
              return { success: true }
            },
          },
        },
      },
    },
  },
})

async function renderPluginsPanel(
  category: ComponentProps<typeof PluginsPanel>['category'] = PluginCategoryEnum.tool,
) {
  const { wrapper } = createConsoleQueryWrapper({
    systemFeatures: { enable_marketplace: false },
    workspacePermissionKeys: ['plugin.delete'],
  })
  const { wrapper: UrlProvider } = createNuqsTestWrapper()
  return render(
    <UrlProvider>
      <PluginsPanel
        category={category}
        githubDialog={createDialogHandle()}
        localPackageDialog={createDialogHandle()}
        layout={({ body, toolbar }) => (
          <>
            {toolbar}
            {body}
          </>
        )}
      />
    </UrlProvider>,
    { wrapper },
  )
}

const deleteButtons = () => page.getByRole('button', { name: 'plugin.action.delete' })
const uninstallDialog = () => page.getByRole('alertdialog', { name: 'plugin.action.delete' })

async function openDeleteForCard(cardName: string, index = 0) {
  await page.getByRole('button', { name: cardName }).hover()
  const button = deleteButtons().nth(index)
  await button.click()
  return button
}

beforeEach(async () => {
  await page.viewport(1024, 720)
  installedPlugins = []
})

describe('installed plugin uninstall dialog', () => {
  it('blocks duplicate submission and dismissal while uninstalling, then focuses the adjacent card', async () => {
    installedPlugins = [
      createPlugin('install-alpha', 'alpha-plugin', 'Alpha Plugin'),
      createPlugin('install-beta', 'beta-plugin', 'Beta Plugin'),
    ]
    await renderPluginsPanel()
    await expect.element(page.getByRole('button', { name: 'Alpha Plugin' })).toBeVisible()
    await expect.element(page.getByRole('button', { name: 'Beta Plugin' })).toBeVisible()

    await openDeleteForCard('Alpha Plugin', 0)
    const dialog = uninstallDialog()
    await expect.element(dialog).toBeVisible()
    await expect.element(dialog).toMatchTextContent('alpha-plugin')

    const pending = hold(fake.console.workspaces.current.plugin.uninstall.post)
    const confirmButton = dialog.getByRole('button', { name: 'common.operation.confirm' })
    const cancelButton = dialog.getByRole('button', { name: 'common.operation.cancel' })

    await confirmButton.click()
    await pending.arrived

    await expect.element(confirmButton).toHaveAttribute('aria-disabled', 'true')
    await expect.element(cancelButton).toBeDisabled()

    await userEvent.keyboard('{Escape}')
    await expect.element(dialog).toBeVisible()

    // Retry via keyboard while the confirm button stays focused and aria-disabled.
    await userEvent.keyboard('{Enter}')
    expect(fake.console.workspaces.current.plugin.uninstall.post).toHaveBeenCalledTimes(1)
    expect(fake.console.workspaces.current.plugin.uninstall.post).toHaveBeenCalledWith({
      body: { plugin_installation_id: 'install-alpha', preserve_credentials: false },
    })

    pending.release()

    await expect.element(dialog).not.toBeInTheDocument()
    await expect.element(page.getByRole('button', { name: 'Alpha Plugin' })).not.toBeInTheDocument()
    await expect.element(page.getByRole('button', { name: 'Beta Plugin' })).toHaveFocus()
  })

  it('returns focus to the delete button when the confirmation is cancelled', async () => {
    installedPlugins = [createPlugin('install-alpha', 'alpha-plugin', 'Alpha Plugin')]
    await renderPluginsPanel()
    await expect.element(page.getByRole('button', { name: 'Alpha Plugin' })).toBeVisible()

    const firstDeleteButton = await openDeleteForCard('Alpha Plugin', 0)
    const dialog = uninstallDialog()
    await expect.element(dialog).toBeVisible()

    await dialog.getByRole('button', { name: 'common.operation.cancel' }).click()
    await expect.element(dialog).not.toBeInTheDocument()
    await expect.element(firstDeleteButton).toHaveFocus()
    expect(fake.console.workspaces.current.plugin.uninstall.post).not.toHaveBeenCalled()
  })

  it.each([
    { kind: 'error' as const, label: 'a request failure' },
    { kind: 'declined' as const, label: 'an unsuccessful response' },
  ])(
    'keeps the confirmation open with an error after $label and allows retrying in place',
    async ({ kind }) => {
      installedPlugins = [
        createPlugin('install-alpha', 'alpha-plugin', 'Alpha Plugin'),
        createPlugin('install-beta', 'beta-plugin', 'Beta Plugin'),
      ]
      if (kind === 'error') {
        fake.console.workspaces.current.plugin.uninstall.post.mockImplementationOnce(() => {
          throw apiError({ status: 500, message: 'Uninstall failed' })
        })
      } else {
        fake.console.workspaces.current.plugin.uninstall.post.mockResolvedValueOnce({
          success: false,
        })
      }

      await renderPluginsPanel()
      await expect.element(page.getByRole('button', { name: 'Alpha Plugin' })).toBeVisible()

      await openDeleteForCard('Alpha Plugin', 0)
      const dialog = uninstallDialog()
      const confirmButton = dialog.getByRole('button', { name: 'common.operation.confirm' })
      const cancelButton = dialog.getByRole('button', { name: 'common.operation.cancel' })

      await confirmButton.click()
      await expect.element(dialog.getByRole('alert')).toBeVisible()
      await expect.element(dialog).toBeVisible()
      await expect.element(cancelButton).toBeEnabled()
      expect(fake.console.workspaces.current.plugin.byCategory.list.get).toHaveBeenCalledTimes(1)

      await confirmButton.click()
      await expect.element(dialog).not.toBeInTheDocument()
      await expect
        .element(page.getByRole('button', { name: 'Alpha Plugin' }))
        .not.toBeInTheDocument()
      await expect.element(page.getByRole('button', { name: 'Beta Plugin' })).toHaveFocus()
      expect(fake.console.workspaces.current.plugin.uninstall.post).toHaveBeenCalledTimes(2)
    },
  )

  it('clears a previous uninstall error when closed and reopened for another plugin', async () => {
    installedPlugins = [
      createPlugin('install-alpha', 'alpha-plugin', 'Alpha Plugin'),
      createPlugin('install-beta', 'beta-plugin', 'Beta Plugin'),
    ]
    fake.console.workspaces.current.plugin.uninstall.post.mockResolvedValueOnce({ success: false })

    await renderPluginsPanel()
    await expect.element(page.getByRole('button', { name: 'Alpha Plugin' })).toBeVisible()

    await openDeleteForCard('Alpha Plugin', 0)
    const dialog = uninstallDialog()
    await dialog.getByRole('button', { name: 'common.operation.confirm' }).click()
    await expect.element(dialog.getByRole('alert')).toBeVisible()

    await dialog.getByRole('button', { name: 'common.operation.cancel' }).click()
    await expect.element(dialog).not.toBeInTheDocument()

    await openDeleteForCard('Beta Plugin', 1)
    await expect.element(dialog).toBeVisible()
    await expect.element(dialog).toMatchTextContent('beta-plugin')
    await expect.element(dialog.getByRole('alert')).not.toBeInTheDocument()
  })

  it('restores focus to the toolbar when the empty state replaces the last plugin', async () => {
    installedPlugins = [createPlugin('install-alpha', 'alpha-plugin', 'Alpha Plugin')]
    await renderPluginsPanel()
    await expect.element(page.getByRole('button', { name: 'Alpha Plugin' })).toBeVisible()

    await openDeleteForCard('Alpha Plugin', 0)
    const dialog = uninstallDialog()
    await dialog.getByRole('button', { name: 'common.operation.confirm' }).click()

    await expect.element(dialog).not.toBeInTheDocument()
    await expect.element(page.getByText('plugin.list.noInstalled')).toBeVisible()
    expect(document.activeElement).toContainElement(
      page.getByRole('searchbox', { name: 'plugin.search' }).element() as HTMLElement,
    )
    expect(document.activeElement).not.toBe(document.body)
  })

  it('restores focus to the category scroll region when uninstalling the last plugin on an integration page', async () => {
    installedPlugins = [
      createPlugin(
        'install-trigger',
        'trigger-plugin',
        'Trigger Plugin',
        PluginCategoryEnum.trigger,
      ),
    ]

    await renderPluginsPanel(PluginCategoryEnum.trigger)
    await expect.element(page.getByRole('button', { name: 'Trigger Plugin' })).toBeVisible()

    await openDeleteForCard('Trigger Plugin', 0)
    const dialog = uninstallDialog()
    await dialog.getByRole('button', { name: 'common.operation.confirm' }).click()

    await expect.element(dialog).not.toBeInTheDocument()
    await expect
      .element(page.getByRole('button', { name: 'Trigger Plugin' }))
      .not.toBeInTheDocument()
    await expect
      .element(page.getByRole('region', { name: 'plugin.categorySingle.trigger' }))
      .toHaveFocus()
  })
})
