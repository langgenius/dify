import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { PluginSource, TaskStatus } from '@/app/components/plugins/types'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import PluginTasks from '../index'

setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        plugin: {
          tasks: {
            get: () => ({
              tasks: [
                {
                  id: 'task-1',
                  status: TaskStatus.failed,
                  completed_plugins: 0,
                  total_plugins: 1,
                  created_at: '2026-06-01T00:00:00Z',
                  updated_at: '2026-06-01T00:00:00Z',
                  plugins: [
                    {
                      plugin_unique_identifier: 'test/github:1.0.0',
                      plugin_id: 'test/github',
                      source: PluginSource.github,
                      status: TaskStatus.failed,
                      message: '',
                      icon: '',
                      labels: { en_US: 'GitHub Plugin' },
                    },
                  ],
                },
              ],
            }),
          },
        },
      },
    },
  },
}))

it('keeps the task list open behind the GitHub installer and returns focus to it', async () => {
  const { wrapper } = createConsoleQueryWrapper({
    features: { plugin_github_install_enabled: true },
    workspacePermissionKeys: ['plugin.install'],
  })
  await render(<PluginTasks />, { wrapper })
  await page.getByRole('button', { name: /^plugin.task.installedError/ }).click()
  const install = page.getByRole('button', { name: 'plugin.task.installFromGithub' })
  await install.click()

  const installer = page.getByRole('dialog', { name: 'plugin.installFromGitHub.installPlugin' })
  const repository = installer.getByRole('textbox', {
    name: 'plugin.installFromGitHub.gitHubRepo',
  })
  await expect.element(repository).toHaveFocus()
  await userEvent.keyboard('https://github.com/owner/repo')
  await expect.element(repository).toHaveValue('https://github.com/owner/repo')

  await userEvent.keyboard('{Escape}')
  await expect.element(installer).not.toBeInTheDocument()
  await expect.element(install).toHaveFocus()
})
