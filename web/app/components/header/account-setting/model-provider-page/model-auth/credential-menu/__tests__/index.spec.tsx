import type { ComponentProps } from 'react'
import type { Credential, CustomModel, ModelProvider } from '../../../declarations'
import { PopoverTrigger } from '@langgenius/dify-ui/popover'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createDeferred } from '@/test/deferred'
import {
  createCredentialProvider,
  credential,
  customModel,
  renderCredentialComponent,
} from '../../../__tests__/credential-test-env'
import { CredentialGroup } from '../credential-group'
import {
  CredentialMenu,
  CredentialMenuAddButton,
  CredentialMenuContent,
  CredentialMenuList,
  CredentialMenuTitle,
} from '../index'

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
type MenuProps = Pick<
  ComponentProps<typeof CredentialGroup>,
  'onSelect' | 'selectedCredentialId'
> & {
  provider?: ModelProvider
  model?: CustomModel
  credentials?: Credential[]
  onRemove?: (credentialId: string) => void
}

function renderMenu(
  {
    provider = createCredentialProvider(),
    model,
    credentials = [credential],
    onRemove,
    ...group
  }: MenuProps = {},
  permissions = ['credential.use', 'credential.create', 'credential.manage'],
) {
  return renderCredentialComponent(
    <CredentialMenu onRemove={onRemove}>
      <PopoverTrigger>Open credentials</PopoverTrigger>
      <CredentialMenuContent>
        <CredentialMenuTitle>Saved credentials</CredentialMenuTitle>
        <CredentialMenuList>
          <CredentialGroup provider={provider} model={model} credentials={credentials} {...group} />
        </CredentialMenuList>
        <CredentialMenuAddButton provider={provider} model={model} />
      </CredentialMenuContent>
    </CredentialMenu>,
    { workspacePermissionKeys: permissions },
  )
}
const openMenu = async (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByRole('button', { name: 'Open credentials' }))

it('hands the chosen credential to the caller, closes, and returns focus to the trigger', async () => {
  const user = userEvent.setup()
  const onSelect = vi.fn()
  renderMenu({ onSelect })
  await openMenu(user)
  expect(screen.getByRole('dialog', { name: 'Saved credentials' })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Key 1' }))
  expect(onSelect).toHaveBeenCalledExactlyOnceWith(credential)
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(screen.getByRole('button', { name: 'Open credentials' })).toHaveFocus()
})
it('marks the current choice only when the caller names one', async () => {
  const user = userEvent.setup()
  const other = { credential_id: 'cred-2', credential_name: 'Key 2' }
  renderMenu({
    credentials: [credential, other],
    selectedCredentialId: 'cred-2',
    onSelect: vi.fn(),
  })
  await openMenu(user)
  expect(screen.getByRole('button', { name: 'Key 1', pressed: false })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Key 2', pressed: true })).toBeInTheDocument()
})
it('opens an empty form for the menu’s model', async () => {
  const user = userEvent.setup()
  renderMenu({ model: customModel })
  await openMenu(user)
  await user.click(screen.getByRole('button', { name: /addModelCredential/ }))
  expect(await screen.findByLabelText(/API key/)).toHaveValue('')
  expect(screen.getByRole('dialog')).toHaveTextContent('gpt-4')
})
async function openMenuWithoutCreation(props: MenuProps, permissions: string[]) {
  const user = userEvent.setup()
  renderMenu(props, permissions)
  await openMenu(user)
  expect(screen.queryByRole('button', { name: /addApiKey/ })).not.toBeInTheDocument()
  return user
}

it('keeps selection and management available without creation', async () => {
  const onSelect = vi.fn()
  const user = await openMenuWithoutCreation({ onSelect }, ['credential.use', 'credential.manage'])
  expect(screen.getByRole('button', { name: 'common.operation.edit' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'common.operation.delete' })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Key 1' }))
  expect(onSelect).toHaveBeenCalledOnce()
})

it('keeps selection available while hiding creation and management for use-only users', async () => {
  const onSelect = vi.fn()
  const user = await openMenuWithoutCreation({ onSelect }, ['credential.use'])
  expect(screen.queryByRole('button', { name: 'common.operation.edit' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.delete' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Key 1' }))
  expect(onSelect).toHaveBeenCalledOnce()
})
it('allows create-only users to open creation without using or managing existing keys', async () => {
  const user = userEvent.setup()
  renderMenu({ onSelect: vi.fn() }, ['credential.create'])
  await openMenu(user)
  expect(screen.queryByRole('button', { name: 'Key 1' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.edit' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.delete' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /addApiKey/ }))
  expect(await screen.findByLabelText(/API key/)).toHaveValue('')
})
it('allows manage-only users to edit the chosen credential', async () => {
  const user = userEvent.setup()
  renderMenu({ onSelect: vi.fn() }, ['credential.manage'])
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
  const onRemove = vi.fn()
  renderMenu({ onRemove }, ['credential.manage'])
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
    query: { credential_id: 'cred-1' },
  })
  await act(async () => pending.reject(new Error('Delete failed')))
  await waitFor(() => expect(confirm).not.toHaveAttribute('aria-disabled', 'true'))
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  expect(confirm).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(requests.remove).toHaveBeenCalledTimes(2)
  expect(requests.remove.mock.calls[1]).toEqual(requests.remove.mock.calls[0])
  await waitFor(() => expect(onRemove).toHaveBeenCalledExactlyOnceWith('cred-1'))
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
})
it('offers no new credential when the provider does not allow custom ones', async () => {
  const user = userEvent.setup()
  renderMenu({ provider: createCredentialProvider({ allow_custom_token: false }) })
  await openMenu(user)
  expect(screen.getByText('Key 1')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /addApiKey/ })).not.toBeInTheDocument()
})
