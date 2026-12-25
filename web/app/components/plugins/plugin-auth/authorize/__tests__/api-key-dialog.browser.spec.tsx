import type { ReactNode } from 'react'
import type { Credential } from '../../types'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import Authorized from '../../authorized'
import { AuthCategory, CredentialTypeEnum } from '../../types'
import AddApiKeyButton from '../add-api-key-button'

const pluginPayload = { category: AuthCategory.tool, provider: 'test-provider' }
const credential = (id: string, name: string): Credential => ({
  id,
  name,
  provider: 'test-provider',
  credential_type: CredentialTypeEnum.API_KEY,
  is_default: false,
  credentials: { api_key: '[__HIDDEN__]' },
})

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        toolProvider: {
          builtin: {
            byProvider: {
              add: { post: () => ({ result: 'success', id: 'created-key' }) },
              update: { post: () => ({ result: 'success' }) },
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
})
const api = () => fake.console.workspaces.current.toolProvider.builtin.byProvider
const dialog = () => page.getByRole('dialog', { name: 'plugin.auth.useApiAuth' })
const save = () => dialog().getByRole('button', { name: 'common.operation.save' })
const cancel = () => dialog().getByRole('button', { name: 'common.operation.cancel' })
const nameInput = () => dialog().getByRole('textbox', { name: 'plugin.auth.authorizationName' })
const secretInput = () => dialog().getByLabelText(/API Key/)
const visibility = (name: RegExp) => dialog().getByRole('button', { name })

async function setup(ui: ReactNode) {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['credential.use', 'credential.create', 'credential.manage'],
  })
  onTestFinished(() => queryClient.clear())
  await render(<Providers>{ui}</Providers>)
}

const openAddDialog = () => page.getByRole('button', { name: 'Add key' }).click()

it('opens another credential without the failed save of the previous one', async () => {
  api().update.post.mockImplementationOnce(() => {
    throw apiError({ status: 500, message: 'Update failed' })
  })
  await setup(
    <Authorized
      pluginPayload={pluginPayload}
      credentials={[credential('first', 'First key'), credential('second', 'Second key')]}
    />,
  )
  const openEditor = async (index: number) => {
    await page.getByRole('button', { name: /plugin.auth.authorizations/ }).click()
    await page.getByRole('button', { name: 'common.operation.edit' }).nth(index).click()
  }
  await openEditor(0)
  await expect.element(nameInput()).toHaveValue('First key')
  await save().click()
  await expect.element(dialog().getByRole('alert')).toHaveTextContent('common.api.actionFailed')
  await cancel().click()
  await expect.element(dialog()).not.toBeInTheDocument()

  await openEditor(1)
  await expect.element(nameInput()).toHaveValue('Second key')
  await expect.element(dialog().getByRole('alert')).not.toBeInTheDocument()
})

it('starts a new API key with the default visibility after a cancelled one', async () => {
  await setup(<AddApiKeyButton pluginPayload={pluginPayload} buttonText="Add key" />)
  await openAddDialog()
  await visibility(/permissionsAllMember/).click()
  await page.getByRole('menuitemradio', { name: /permissionsOnlyMe/ }).click()
  await expect.element(visibility(/permissionsOnlyMe/)).toBeVisible()
  await cancel().click()
  await expect.element(dialog()).not.toBeInTheDocument()

  await openAddDialog()
  await expect.element(visibility(/permissionsAllMember/)).toBeVisible()
})

it('validates the key and creates the credential with the entered name and visibility', async () => {
  const onUpdate = vi.fn()
  await setup(
    <AddApiKeyButton pluginPayload={pluginPayload} buttonText="Add key" onUpdate={onUpdate} />,
  )
  await openAddDialog()
  await save().click()
  expect(api().add.post).not.toHaveBeenCalled()
  await secretInput().fill('sk-123')
  await nameInput().fill('My key')
  await visibility(/permissionsAllMember/).click()
  await page.getByRole('menuitemradio', { name: /permissionsOnlyMe/ }).click()
  await save().click()

  await expect.element(dialog()).not.toBeInTheDocument()
  expect(api().add.post).toHaveBeenCalledExactlyOnceWith({
    params: { provider: 'test-provider' },
    body: {
      credentials: { api_key: 'sk-123' },
      name: 'My key',
      type: 'api-key',
      visibility: 'only_me',
    },
  })
  expect(onUpdate).toHaveBeenCalledOnce()
})

it('stays open while the save is pending, then closes', async () => {
  const pending = hold(api().add.post)
  await setup(<AddApiKeyButton pluginPayload={pluginPayload} buttonText="Add key" />)
  await openAddDialog()
  await secretInput().fill('sk-123')
  await save().click()
  await pending.arrived
  await expect.element(save()).toBeDisabled()
  await expect.element(cancel()).toBeDisabled()
  await userEvent.keyboard('{Escape}')
  await dialog().getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(dialog()).toBeVisible()

  pending.release()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(api().add.post).toHaveBeenCalledOnce()
})

it('offers a retry instead of Save when the form cannot be loaded', async () => {
  api().credential.schema.byCredentialType.get.mockImplementationOnce(() => {
    throw apiError({ status: 500, message: 'Schema failed' })
  })
  await setup(<AddApiKeyButton pluginPayload={pluginPayload} buttonText="Add key" />)
  await openAddDialog()
  await expect.element(dialog().getByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  await expect.element(save()).not.toBeInTheDocument()
  await expect.element(cancel()).toBeEnabled()

  await dialog().getByRole('button', { name: 'common.operation.retry' }).click()
  await expect.element(secretInput()).toBeVisible()
  await expect.element(save()).toBeEnabled()
  await expect.element(dialog().getByRole('alert')).not.toBeInTheDocument()
})

it('keeps the popover that holds the button open while the form is edited', async () => {
  await setup(
    <Popover>
      <PopoverTrigger render={<button type="button">Credentials</button>} />
      <PopoverContent aria-label="Credentials">
        <AddApiKeyButton pluginPayload={pluginPayload} buttonText="Add key" />
      </PopoverContent>
    </Popover>,
  )
  await page.getByRole('button', { name: 'Credentials' }).click()
  await openAddDialog()
  await secretInput().click()
  await userEvent.keyboard('secret')
  await expect.element(secretInput()).toHaveValue('secret')
  await cancel().click()
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: 'Add key' })).toHaveFocus()
})

it('edits the second credential when it is opened while the dialog of the first one closes', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  await setup(
    <Authorized
      pluginPayload={pluginPayload}
      credentials={[credential('first', 'First key'), credential('second', 'Second key')]}
    />,
  )
  // Called on the element, so the held exit transition cannot get in the way of the pointer.
  const click = (element: Element) => (element as HTMLElement).click()
  const openEditor = async (index: number) => {
    click(
      page
        .getByRole('button', { name: /plugin.auth.authorizations/, includeHidden: true })
        .element(),
    )
    const edit = page
      .getByRole('button', { name: 'common.operation.edit', includeHidden: true })
      .nth(index)
    await expect.element(edit).toBeInTheDocument()
    click(edit.element())
  }
  await openEditor(0)
  await expect.element(nameInput()).toHaveValue('First key')
  await nameInput().fill('Edited first key')
  // Only a fully shown dialog has an exit transition to hold.
  await expect.element(dialog()).toHaveStyle({ opacity: '1' })

  const closing = dialog().element()
  // Holds the exit transition so the first dialog is still on screen.
  closing.addEventListener('transitionrun', (event) => {
    if (event.target !== closing || !closing.hasAttribute('data-ending-style')) return
    for (const animation of closing.getAnimations()) animation.pause()
  })
  await cancel().click()
  await expect.element(page.elementLocator(closing)).toHaveAttribute('data-closed')
  await openEditor(1)

  await expect.element(nameInput()).toHaveValue('Second key')
  await save().click()
  await expect.poll(() => api().update.post.mock.calls.length).toBe(1)
  expect(api().update.post).toHaveBeenCalledWith({
    params: { provider: 'test-provider' },
    body: expect.objectContaining({ credential_id: 'second', name: 'Second key' }),
  })
})

it('keeps the saved secret when an edit to it is undone while an API key is renamed', async () => {
  await setup(
    <Authorized
      pluginPayload={pluginPayload}
      credentials={[{ ...credential('first', 'First key'), credentials: { api_key: 'ab****yz' } }]}
    />,
  )
  await page.getByRole('button', { name: /plugin.auth.authorization/ }).click()
  await page.getByRole('button', { name: 'common.operation.edit' }).click()
  await expect.element(secretInput()).toHaveValue('ab****yz')
  await secretInput().fill('ab****yz-typo')
  await secretInput().fill('ab****yz')
  await nameInput().fill('Renamed key')
  await save().click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(api().update.post).toHaveBeenCalledExactlyOnceWith({
    params: { provider: 'test-provider' },
    body: {
      credential_id: 'first',
      name: 'Renamed key',
      credentials: { api_key: '[__HIDDEN__]' },
    },
  })
})

it('creates an API key with the default secret of its schema', async () => {
  api().credential.schema.byCredentialType.get.mockImplementation(() => [
    {
      name: 'api_key',
      label: { en_US: 'API Key' },
      type: 'secret-input',
      required: true,
      default: 'schema-default',
    },
  ])
  await setup(<AddApiKeyButton pluginPayload={pluginPayload} buttonText="Add key" />)
  await openAddDialog()
  await expect.element(secretInput()).toHaveValue('schema-default')
  await save().click()
  await expect.element(dialog()).not.toBeInTheDocument()
  expect(api().add.post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      body: expect.objectContaining({ credentials: { api_key: 'schema-default' } }),
    }),
  )
})
