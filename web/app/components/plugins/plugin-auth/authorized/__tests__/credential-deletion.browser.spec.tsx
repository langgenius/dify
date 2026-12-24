import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { AuthCategory, CredentialTypeEnum } from '../../types'
import Authorized from '../index'

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        toolProvider: {
          builtin: {
            byProvider: {
              delete: { post: () => ({ result: 'success' }) },
              credential: {
                schema: {
                  byCredentialType: {
                    get: () => [
                      {
                        name: 'api_key',
                        label: { en_US: 'API Key' },
                        type: 'secret-input',
                        required: true,
                      },
                    ],
                  },
                },
              },
            },
          },
        },
      },
    },
  },
}))
const deleteCredential = () =>
  fake.console.workspaces.current.toolProvider.builtin.byProvider.delete.post

const trigger = () => page.getByRole('button', { name: /plugin.auth.authorization/ })
const confirmation = () =>
  page.getByRole('alertdialog', { name: 'datasetDocuments.list.delete.title' })
const editor = () => page.getByRole('dialog', { name: 'plugin.auth.useApiAuth' })

async function setup(onUpdate: () => void) {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    queryClient: createConsoleQueryClient({ caches: createErrorToastCaches() }),
    workspacePermissionKeys: ['credential.use', 'credential.create', 'credential.manage'],
  })
  onTestFinished(() => queryClient.clear())
  await render(
    <Providers>
      <Authorized
        pluginPayload={{ category: AuthCategory.tool, provider: 'test-provider' }}
        credentials={[
          {
            id: 'credential-a',
            name: 'Primary key',
            provider: 'test-provider',
            credential_type: CredentialTypeEnum.API_KEY,
            is_default: false,
            credentials: { api_key: 'first-secret' },
          },
        ]}
        onUpdate={onUpdate}
      />
      <AppToaster />
    </Providers>,
  )
}

it('retries a failed deletion from the editor without losing its unsaved name', async () => {
  const pending = hold(deleteCredential())
  const onUpdate = vi.fn()
  await setup(onUpdate)
  await trigger().click()
  await page.getByRole('button', { name: 'common.operation.edit' }).click()
  const name = editor().getByRole('textbox', { name: 'plugin.auth.authorizationName' })
  await name.fill('Unsaved name')
  const remove = editor().getByRole('button', { name: 'common.operation.remove' })
  await remove.click()
  await expect.element(confirmation()).toBeVisible()
  // The confirmation shares the editor's backdrop instead of dimming the page a second time.
  expect(document.querySelectorAll('[role="presentation"][data-open]')).toHaveLength(1)
  const cancel = confirmation().getByRole('button', { name: 'common.operation.cancel' })
  const confirm = confirmation().getByRole('button', { name: 'common.operation.confirm' })

  await userEvent.keyboard('{Escape}')
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(remove).toHaveFocus()
  await expect.element(name).toHaveValue('Unsaved name')

  await remove.click()
  await confirm.click()
  await pending.arrived
  await expect.element(confirm).toHaveAttribute('aria-disabled', 'true')
  await userEvent.keyboard('{Enter}')
  await expect.element(cancel).toBeDisabled()
  await userEvent.keyboard('{Escape}')
  await expect.element(confirmation()).toBeVisible()
  expect(deleteCredential()).toHaveBeenCalledOnce()

  pending.reject(apiError({ status: 500, message: 'Deletion failed' }))
  await expect.element(cancel).toBeEnabled()
  await expect.element(page.getByText('Deletion failed')).toBeVisible()
  await expect.element(confirmation()).toBeVisible()
  expect(onUpdate).not.toHaveBeenCalled()
  await cancel.click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(remove).toHaveFocus()
  await expect.element(name).toHaveValue('Unsaved name')

  await remove.click()
  await confirm.click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(editor()).not.toBeInTheDocument()
  await expect.element(page.getByText('common.api.actionSuccess', { exact: true })).toBeVisible()
  await expect.element(trigger()).toHaveFocus()
  expect(deleteCredential()).toHaveBeenCalledTimes(2)
  expect(onUpdate).toHaveBeenCalledOnce()
})

it('keeps the list confirmation open for retry and returns focus to the credentials trigger', async () => {
  const pending = hold(deleteCredential())
  const onUpdate = vi.fn()
  await setup(onUpdate)
  await trigger().click()
  await page.getByRole('button', { name: 'common.operation.delete' }).click()
  await expect.element(confirmation()).toBeVisible()
  await expect.element(page.getByText('API Keys', { exact: true })).not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(trigger()).toHaveFocus()

  await trigger().click()
  await page.getByRole('button', { name: 'common.operation.delete' }).click()
  const confirm = confirmation().getByRole('button', { name: 'common.operation.confirm' })
  await confirm.click()
  await pending.arrived
  await userEvent.keyboard('{Escape}')
  await expect.element(confirmation()).toBeVisible()
  pending.reject(apiError({ status: 500, message: 'Deletion failed' }))
  await expect.element(confirm).not.toHaveAttribute('aria-disabled', 'true')
  await expect.element(confirmation()).toBeVisible()
  await confirm.click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  expect(deleteCredential()).toHaveBeenCalledTimes(2)
  expect(onUpdate).toHaveBeenCalledOnce()
})
