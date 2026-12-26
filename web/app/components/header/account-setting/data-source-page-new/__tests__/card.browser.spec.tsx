import type { DatasourceProviderAuthResponse } from '@dify/contracts/api/console/auth/types.gen'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { CredentialTypeEnum } from '@/app/components/plugins/plugin-auth/types'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { Card } from '../card'

const item: DatasourceProviderAuthResponse = {
  author: 'Test Author',
  provider: 'test-provider',
  plugin_id: 'test-plugin-id',
  plugin_unique_identifier: 'test-author/test-name:1.2.0@checksum',
  icon: '',
  name: 'test-name',
  label: { en_US: 'Test Label' },
  description: { en_US: 'Test Description' },
  credential_schema: [
    { name: 'apiKey', type: 'text-input', label: { en_US: 'API Key' }, required: true },
  ],
  oauth_schema: null,
  credentials_list: [
    {
      id: 'c1',
      name: 'Credential 1',
      credential: { apiKey: 'key1' },
      type: CredentialTypeEnum.API_KEY,
      is_default: true,
      avatar_url: 'avatar1',
    },
  ],
}

const fake = setupFakeApi({
  console: {
    auth: {
      plugin: {
        datasource: {
          byProviderId: {
            get: () => ({ result: [] }),
            delete: { post: () => ({ result: 'success' }) },
          },
        },
      },
    },
  },
})
const deletion = () => fake.console.auth.plugin.datasource.byProviderId.delete.post
const editor = () => page.getByRole('dialog', { name: 'plugin.auth.useApiAuth' })
const confirmation = () =>
  page.getByRole('alertdialog', { name: 'datasetDocuments.list.delete.title' })
const actions = () => page.getByRole('button', { name: 'common.operation.more Credential 1' })

async function setup() {
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    queryClient: createConsoleQueryClient({ caches: createErrorToastCaches() }),
    workspacePermissionKeys: ['credential.use', 'credential.create', 'credential.manage'],
  })
  onTestFinished(() => queryClient.clear())
  const listKey = consoleQuery.auth.plugin.datasource.list.get.queryKey()
  queryClient.setQueryData(listKey, { result: [] })
  await render(
    <Wrapper>
      <Card item={item} />
      <AppToaster />
    </Wrapper>,
  )
  return { isListInvalidated: () => queryClient.getQueryState(listKey)?.isInvalidated }
}

it('retries a failed deletion from the editor without losing its unsaved name', async () => {
  const pending = hold(deletion())
  const { isListInvalidated } = await setup()
  await actions().click()
  await page.getByRole('menuitem', { name: 'common.operation.edit' }).click()
  const name = editor().getByRole('textbox', { name: 'plugin.auth.authorizationName' })
  await name.fill('Unsaved name')
  const remove = editor().getByRole('button', { name: 'common.operation.remove' })
  await remove.click()
  await expect.element(confirmation()).toBeVisible()
  // The confirmation shares the editor's backdrop instead of dimming the page a second time.
  expect(document.querySelectorAll('[role="presentation"][data-open]')).toHaveLength(1)
  const cancel = confirmation().getByRole('button', { name: 'common.operation.cancel' })
  const confirm = confirmation().getByRole('button', { name: 'common.operation.confirm' })

  await confirm.click()
  await pending.arrived
  await expect.element(cancel).toBeDisabled()
  await userEvent.keyboard('{Escape}')
  await expect.element(confirmation()).toBeVisible()
  expect(deletion()).toHaveBeenCalledOnce()
  pending.reject(apiError({ status: 500, message: 'Deletion failed' }))
  await expect.element(cancel).toBeEnabled()
  await expect.element(page.getByText('Deletion failed')).toBeVisible()
  expect(isListInvalidated()).toBe(false)

  await cancel.click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(remove).toHaveFocus()
  await expect.element(name).toHaveValue('Unsaved name')

  await remove.click()
  await confirm.click()
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(editor()).not.toBeInTheDocument()
  await expect.element(page.getByText('common.api.actionSuccess', { exact: true })).toBeVisible()
  expect(deletion()).toHaveBeenCalledTimes(2)
  expect(isListInvalidated()).toBe(true)
})

it('returns focus to the credential menu when a deletion chosen there is cancelled', async () => {
  await setup()
  await actions().click()
  await page.getByRole('menuitem', { name: 'common.operation.remove' }).click()
  await expect.element(confirmation()).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(confirmation()).not.toBeInTheDocument()
  await expect.element(actions()).toHaveFocus()
  expect(deletion()).not.toHaveBeenCalled()
})
