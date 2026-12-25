import type { ComponentProps } from 'react'
import type { UpdateFromGitHubPayload } from '../../../types'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { createPluginDeclarationFixture, createPluginEntity } from '@/test/fixtures/plugin'
import useHideLogic from '../../hooks/use-hide-logic'
import { GitHubInstallContent } from '../dialog'
import Installer from '../index'

function InstallFromGitHub(
  props: Omit<ComponentProps<typeof Installer>, 'onStartInstalling' | 'onFinishInstalling'>,
) {
  const { popupRef, foldAnimInto, handleStartToInstall, setIsInstalling } = useHideLogic(
    props.onClose,
  )
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) foldAnimInto()
      }}
    >
      <GitHubInstallContent popupRef={popupRef}>
        <Installer
          {...props}
          onStartInstalling={handleStartToInstall}
          onFinishInstalling={() => setIsInstalling(false)}
        />
      </GitHubInstallContent>
    </Dialog>
  )
}

const { uploadGitHub, updateFromGitHub } = vi.hoisted(() => ({
  uploadGitHub: vi.fn(),
  updateFromGitHub: vi.fn(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.list.installations.ids.post': async () => ({
        plugins: [
          createPluginEntity({
            plugin_id: 'test/github',
            plugin_unique_identifier: 'test/github:1.0.0@hash',
          }),
        ],
      }),
      'workspaces.current.plugin.tasks.get': async () => ({ tasks: [] }),
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.plugin.upload.github.post': uploadGitHub,
      'workspaces.current.plugin.upgrade.github.post': updateFromGitHub,
    }),
  }
})
// Model/tool catalog refresh is covered by its own hook tests.
vi.mock('../../hooks/use-refresh-plugin-list', () => ({
  default: () => ({ refreshPluginList: vi.fn() }),
}))

const github: UpdateFromGitHubPayload = {
  originalPackageInfo: {
    id: 'test/github:1.0.0@hash',
    repo: 'owner/repo',
    version: 'v1.0.0',
    package: 'plugin.difypkg',
    releases: [
      {
        tag_name: 'v1.0.0',
        assets: [
          {
            id: 1,
            name: 'plugin.difypkg',
            browser_download_url:
              'https://github.com/owner/repo/releases/download/v1.0.0/plugin.difypkg',
          },
        ],
      },
      {
        tag_name: 'v2.0.0',
        assets: [
          {
            id: 2,
            name: 'plugin.difypkg',
            browser_download_url:
              'https://github.com/owner/repo/releases/download/v2.0.0/plugin.difypkg',
          },
        ],
      },
    ],
  },
}
beforeEach(() => vi.resetAllMocks())

it('updates a GitHub plugin using the selected release and the existing installation identifier', async () => {
  const user = userEvent.setup()
  uploadGitHub.mockResolvedValueOnce({
    unique_identifier: 'test/github:2.0.0@hash',
    manifest: createPluginDeclarationFixture({ version: '2.0.0' }),
  })
  updateFromGitHub.mockResolvedValueOnce({ all_installed: true, task_id: '' })
  const onSave = vi.fn()
  const onCancel = vi.fn()
  render(<InstallFromGitHub updatePayload={github} onSuccess={onSave} onClose={onCancel} />, {
    workspacePermissionKeys: ['plugin.install'],
  })

  await user.click(screen.getByRole('combobox', { name: 'plugin.installFromGitHub.selectVersion' }))
  expect(await screen.findByRole('option', { name: /v1\.0\.0.*INSTALLED/ })).toBeInTheDocument()
  await user.click(await screen.findByRole('option', { name: 'v2.0.0' }))
  expect(
    screen.getByRole('combobox', { name: 'plugin.installFromGitHub.selectVersion' }),
  ).toHaveTextContent('v1.0.0 -> v2.0.0')
  expect(screen.queryByRole('button', { name: 'plugin.installModal.back' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('combobox', { name: 'plugin.installFromGitHub.selectPackage' }))
  await user.click(await screen.findByRole('option', { name: 'plugin.difypkg' }))
  await user.click(screen.getByRole('button', { name: 'plugin.installModal.next' }))
  const install = await screen.findByRole('button', { name: 'plugin.installModal.install' })
  expect(uploadGitHub).toHaveBeenCalledExactlyOnceWith({
    body: { repo: 'owner/repo', version: 'v2.0.0', package: 'plugin.difypkg' },
  })
  await waitFor(() => expect(install).toBeEnabled())
  await user.click(install)
  await screen.findByRole('dialog', { name: 'plugin.installFromGitHub.installedSuccessfully' })

  expect(updateFromGitHub).toHaveBeenCalledExactlyOnceWith({
    body: {
      repo: 'owner/repo',
      version: 'v2.0.0',
      package: 'plugin.difypkg',
      original_plugin_unique_identifier: 'test/github:1.0.0@hash',
      new_plugin_unique_identifier: 'test/github:2.0.0@hash',
    },
  })
  expect(onSave).toHaveBeenCalledOnce()
  expect(onCancel).not.toHaveBeenCalled()
})
