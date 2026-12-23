import type { ComponentProps } from 'react'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createDeferred } from '@/test/deferred'
import {
  createCredentialProvider,
  credential,
  customModel,
  renderCredentialComponent,
} from '../../../__tests__/credential-test-env'
import { FormTypeEnum } from '../../../declarations'
import Authorized from '../index'

const requests = vi.hoisted(() => ({ remove: vi.fn() }))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.modelProviders.byProvider.credentials.delete': requests.remove,
      'workspaces.current.modelProviders.byProvider.models.credentials.get': () => ({
        credentials: { api_key: 'saved-secret' },
        available_credentials: [credential],
      }),
      'workspaces.current.modelProviders.byProvider.credentials.get': () => ({
        credentials: { api_key: 'saved-secret' },
      }),
    }),
  }
})
beforeEach(() => {
  requests.remove.mockResolvedValue({ result: 'success' })
})
const items = [{ model: customModel, credentials: [credential] }]
function renderMenu(
  props: Partial<ComponentProps<typeof Authorized>> = {},
  permissions = ['credential.use', 'credential.create', 'credential.manage'],
) {
  return renderCredentialComponent(
    <Authorized
      provider={createCredentialProvider()}
      items={items}
      renderTrigger={(open, props) => (
        <button {...props} type="button">
          {open ? 'Close credentials' : 'Open credentials'}
        </button>
      )}
      {...props}
    />,
    { workspacePermissionKeys: permissions },
  )
}
const openMenu = async (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByRole('button', { name: 'Open credentials' }))

it('hands the chosen credential and its model to the caller', async () => {
  const user = userEvent.setup()
  const onItemClick = vi.fn()
  renderMenu({ onItemClick })
  await openMenu(user)
  await user.click(screen.getByRole('button', { name: 'Key 1' }))
  expect(onItemClick).toHaveBeenCalledExactlyOnceWith(credential, customModel)
})
it('opens an empty API-key form directly from the trigger', async () => {
  const user = userEvent.setup()
  renderMenu({ triggerOnlyOpenModal: true })
  await openMenu(user)
  expect(await screen.findByLabelText(/API key/)).toHaveValue('')
  expect(screen.getByRole('textbox', { name: /authorizationName/ })).toHaveValue('')
})
it('opens model credential creation with the fixed model fields', async () => {
  const user = userEvent.setup()
  renderMenu({
    isModelCredential: true,
    model: customModel,
  })
  await openMenu(user)
  await user.click(screen.getByRole('button', { name: /addModelCredential/ }))
  expect(await screen.findByLabelText(/API key/)).toHaveValue('')
  expect(screen.getByRole('dialog')).toHaveTextContent('gpt-4')
})
it('shows the fields that depend on the model type when the trigger opens the form', async () => {
  const user = userEvent.setup()
  const dependentField = {
    name: 'context_size',
    variable: 'context_size',
    label: { en_US: 'Context size', zh_Hans: 'Context size' },
    type: FormTypeEnum.textInput,
    required: false,
    show_on: [{ variable: '__model_type', value: customModel.model_type }],
  }
  const provider = createCredentialProvider()
  renderMenu({
    provider: {
      ...provider,
      model_credential_schema: {
        ...provider.model_credential_schema!,
        credential_form_schemas: [dependentField],
      },
    },
    isModelCredential: true,
    model: customModel,
    triggerOnlyOpenModal: true,
    items: [],
  })
  await openMenu(user)
  expect(await screen.findByRole('textbox', { name: 'Context size' })).toBeInTheDocument()
})
async function openMenuWithoutCreation(
  props: Partial<ComponentProps<typeof Authorized>>,
  permissions: string[],
) {
  const user = userEvent.setup()
  renderMenu(props, permissions)
  await openMenu(user)
  expect(screen.queryByRole('button', { name: /addApiKey/ })).not.toBeInTheDocument()
  return user
}

it('keeps selection and management available when creation is explicitly hidden', async () => {
  const onItemClick = vi.fn()
  const user = await openMenuWithoutCreation({ hideAddAction: true, onItemClick }, [
    'credential.use',
    'credential.manage',
  ])
  expect(screen.getByRole('button', { name: 'common.operation.edit' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'common.operation.delete' })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Key 1' }))
  expect(onItemClick).toHaveBeenCalledOnce()
})

it('keeps selection available while hiding creation and management for use-only users', async () => {
  const onItemClick = vi.fn()
  const user = await openMenuWithoutCreation({ onItemClick }, ['credential.use'])
  expect(screen.queryByRole('button', { name: 'common.operation.edit' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.delete' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Key 1' }))
  expect(onItemClick).toHaveBeenCalledOnce()
})
it('allows create-only users to open creation without using or managing existing keys', async () => {
  const user = userEvent.setup()
  renderMenu({}, ['credential.create'])
  await openMenu(user)
  expect(screen.queryByRole('button', { name: 'Key 1' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.edit' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.delete' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /addApiKey/ }))
  expect(await screen.findByLabelText(/API key/)).toHaveValue('')
})
it('allows manage-only users to edit the chosen credential', async () => {
  const user = userEvent.setup()
  renderMenu({}, ['credential.manage'])
  await openMenu(user)
  expect(screen.queryByRole('button', { name: 'Key 1' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /addApiKey/ })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.edit' }))
  expect(await screen.findByRole('textbox', { name: /authorizationName/ })).toHaveValue('Key 1')
  expect(await screen.findByLabelText(/API key/)).toHaveValue('saved-secret')
})
it('allows cancel before deleting, holds the confirmation during the request, and retries after failure', async () => {
  const user = userEvent.setup()
  const pending = createDeferred<{ result: string }>()
  requests.remove.mockReturnValueOnce(pending.promise)
  renderMenu({}, ['credential.manage'])
  await openMenu(user)
  await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
  await user.click(
    within(screen.getByRole('alertdialog')).getByRole('button', {
      name: 'common.operation.cancel',
    }),
  )
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  expect(requests.remove).not.toHaveBeenCalled()
  await openMenu(user)
  await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
  const confirm = within(screen.getByRole('alertdialog')).getByRole('button', {
    name: 'common.operation.confirm',
  })
  await user.dblClick(confirm)
  await user.keyboard('{Escape}')
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  expect(confirm).toHaveFocus()
  expect(confirm).toHaveAttribute('aria-disabled', 'true')
  await user.keyboard('{Enter}')
  await user.click(
    within(screen.getByRole('alertdialog')).getByRole('button', {
      name: 'common.operation.cancel',
    }),
  )
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  expect(requests.remove).toHaveBeenCalledExactlyOnceWith({
    params: { provider: 'openai' },
    body: { credential_id: 'cred-1' },
  })
  await act(async () => pending.reject(new Error('Delete failed')))
  await waitFor(() => expect(confirm).not.toHaveAttribute('aria-disabled', 'true'))
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  expect(confirm).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(requests.remove).toHaveBeenCalledTimes(2)
  expect(requests.remove.mock.calls[1]).toEqual(requests.remove.mock.calls[0])
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
})
it.each([
  { allow_custom_token: false, disabled: false },
  { allow_custom_token: true, disabled: true },
])('blocks direct creation for %j', async ({ allow_custom_token, disabled }) => {
  const user = userEvent.setup()
  renderMenu({
    provider: createCredentialProvider({ allow_custom_token }),
    disabled,
    triggerOnlyOpenModal: true,
    items: [],
  })
  await openMenu(user)
  expect(screen.queryByLabelText(/API key/)).not.toBeInTheDocument()
})
