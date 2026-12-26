import type { ApiBasedExtensionResponse } from '@dify/contracts/api/console/api-based-extension/types.gen'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { hold, setupFakeApi } from '@/test/fake-api'
import { ApiBasedExtensionPage } from '../index'
import { ApiBasedExtensionSelector } from '../selector'

const extension: ApiBasedExtensionResponse = {
  id: '00000000-0000-4000-8000-000000000001',
  name: 'Lookup',
  api_endpoint: 'https://api.test',
  api_key: 'secret-key',
}

const fake = setupFakeApi({
  console: {
    apiBasedExtension: {
      get: () => [extension],
      byId: { post: () => ({ ...extension, name: 'Renamed' }) },
    },
  },
})

const addDialog = () => page.getByRole('dialog', { name: 'common.apiBasedExtension.modal.title' })
const editDialog = () =>
  page.getByRole('dialog', { name: 'common.apiBasedExtension.modal.editTitle' })
const nameField = () => page.getByLabelText('common.apiBasedExtension.modal.name.title')

// The row shows its actions on hover.
const openEditor = async () => {
  await page.getByText('https://api.test').hover()
  await page.getByRole('button', { name: 'common.operation.edit Lookup' }).click()
}

async function renderPage() {
  await page.viewport(1280, 800)
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['api_extension.manage'],
  })
  await render(
    <Wrapper>
      <ApiBasedExtensionPage
        layout={({ body, toolbar }) => (
          <>
            {toolbar}
            {body}
          </>
        )}
      />
    </Wrapper>,
  )
  return queryClient
}

it('opens Add empty after Edit, and returns focus to the button that opened each', async () => {
  await renderPage()
  const edit = page.getByRole('button', { name: 'common.operation.edit Lookup' })
  await expect.element(edit).toHaveAttribute('aria-haspopup', 'dialog')
  await openEditor()
  await expect.element(editDialog()).toBeVisible()
  await expect.element(nameField()).toHaveValue('Lookup')
  await userEvent.keyboard('{Escape}')
  await expect.element(editDialog()).not.toBeInTheDocument()
  await expect.element(edit).toHaveFocus()

  const add = page.getByRole('button', { name: 'common.apiBasedExtension.add' })
  await expect.element(add).toHaveAttribute('aria-haspopup', 'dialog')
  await add.click()
  await expect.element(addDialog()).toBeVisible()
  await expect.element(nameField()).toHaveValue('')
  await page.getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(addDialog()).not.toBeInTheDocument()
  await expect.element(add).toHaveFocus()
})

it('stays open while saving and closes onto the updated list', async () => {
  await renderPage()
  await openEditor()
  const pending = hold(fake.console.apiBasedExtension.byId.post)
  await page.getByRole('button', { name: 'common.operation.save' }).click()
  await pending.arrived
  await expect.element(page.getByRole('button', { name: 'common.operation.cancel' })).toBeDisabled()
  await userEvent.keyboard('{Escape}')
  await expect.element(editDialog()).toBeVisible()
  await expect.element(editDialog()).not.toHaveAttribute('data-closed')

  pending.release()
  await expect.element(editDialog()).not.toBeInTheDocument()
  await expect.element(page.getByText('Renamed', { exact: true })).toBeInTheDocument()
})

it('returns focus to the selector when adding from it is cancelled', async () => {
  const { wrapper: Wrapper } = createConsoleQueryWrapper()
  await render(
    <Wrapper>
      <NuqsTestingAdapter>
        <ApiBasedExtensionSelector value={extension.id} onChange={() => {}} />
      </NuqsTestingAdapter>
    </Wrapper>,
  )
  const selector = page.getByRole('button', { name: /^Lookup/ })
  await selector.click()
  await page.getByRole('button', { name: 'common.operation.add' }).click()
  await expect.element(addDialog()).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(addDialog()).not.toBeInTheDocument()
  await expect.element(selector).toHaveFocus()
})

it('keeps the saved key when the list brings a new mask while the extension is renamed', async () => {
  const queryClient = await renderPage()
  await openEditor()
  const key = page.getByLabelText('common.apiBasedExtension.modal.apiKey.title')
  await expect.element(key).toHaveValue('secret-key')
  queryClient.setQueryData(consoleQuery.apiBasedExtension.get.queryKey(), [
    { ...extension, api_endpoint: 'https://rotated.test', api_key: 'rotated-key' },
  ])
  await expect.element(page.getByText('https://rotated.test')).toBeInTheDocument()

  await nameField().fill('Renamed')
  await page.getByRole('button', { name: 'common.operation.save' }).click()
  await expect.element(editDialog()).not.toBeInTheDocument()
  expect(fake.console.apiBasedExtension.byId.post).toHaveBeenCalledExactlyOnceWith({
    params: { id: extension.id },
    body: { name: 'Renamed', api_endpoint: 'https://api.test', api_key: '[__HIDDEN__]' },
  })
})
