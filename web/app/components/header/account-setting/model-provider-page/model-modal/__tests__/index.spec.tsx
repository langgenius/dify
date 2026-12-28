import type { CredentialDialogPayload } from '../handle'
import { useQuery } from '@tanstack/react-query'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import {
  createCredentialProvider,
  credential,
  customModel,
  renderCredentialComponent,
} from '../../__tests__/credential-test-env'
import { useModelProviderListExpanded } from '../../atoms'
import { FormTypeEnum, ModelTypeEnum } from '../../declarations'
import { modelCredentialDialog } from '../handle'

const requests = vi.hoisted(() => ({
  provider: vi.fn(),
  providerPut: vi.fn(),
  providerGet: vi.fn(),
  model: vi.fn(),
  remove: vi.fn(),
  activate: vi.fn(),
  modelGet: vi.fn(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.modelProviders.byProvider.credentials.get': requests.providerGet,
      'workspaces.current.modelProviders.byProvider.credentials.post': requests.provider,
      'workspaces.current.modelProviders.byProvider.credentials.put': requests.providerPut,
      'workspaces.current.modelProviders.byProvider.models.credentials.post': requests.model,
      'workspaces.current.modelProviders.byProvider.credentials.delete': requests.remove,
      'workspaces.current.modelProviders.byProvider.models.credentials.switch.post':
        requests.activate,
      'workspaces.current.modelProviders.byProvider.models.credentials.get': requests.modelGet,
    }),
  }
})
beforeAll(async () => {
  // Load the real lazy form before measuring its user interactions.
  await import('../credential-form')
})
beforeEach(() => {
  requests.provider.mockResolvedValue({ result: 'success' })
  requests.providerPut.mockResolvedValue({ result: 'success' })
  requests.providerGet.mockResolvedValue({ credentials: {} })
  requests.model.mockResolvedValue({ result: 'success' })
  requests.remove.mockResolvedValue(undefined)
  requests.activate.mockResolvedValue({ result: 'success' })
  requests.modelGet.mockResolvedValue({ credentials: {}, available_credentials: [] })
})
function ProviderModels() {
  return useModelProviderListExpanded('openai') ? <p>Models of OpenAI</p> : null
}
function renderModal(
  payload: CredentialDialogPayload = {
    type: 'provider-credential',
    provider: createCredentialProvider(),
  },
) {
  // Like the app's client: a successful write refreshes the domains its policy names.
  const queryClient = createConsoleQueryClient({ invalidation: createMutationInvalidation() })
  renderCredentialComponent(<ProviderModels />, { queryClient })
  act(() => modelCredentialDialog.openWithPayload(payload))
  return { queryClient }
}
async function fill(user: ReturnType<typeof userEvent.setup>) {
  await user.type(
    await screen.findByRole('textbox', { name: /authorizationName/ }),
    'My credential',
  )
  await user.type(screen.getByLabelText(/API key/), 'secret')
}
it('blocks invalid credentials then saves the entered values through the real auth owner', async () => {
  const user = userEvent.setup()
  const onSave = vi.fn()
  renderModal({ type: 'provider-credential', provider: createCredentialProvider(), onSave })
  await user.click(await screen.findByRole('button', { name: 'common.operation.save' }))
  expect(requests.provider).not.toHaveBeenCalled()
  await fill(user)
  await user.click(await screen.findByRole('button', { name: 'common.operation.save' }))
  await waitFor(() =>
    expect(requests.provider).toHaveBeenCalledExactlyOnceWith({
      params: { provider: 'openai' },
      body: { credential_id: undefined, credentials: { api_key: 'secret' }, name: 'My credential' },
    }),
  )
  expect(onSave).toHaveBeenCalledWith(undefined, {
    name: 'My credential',
    credentials: { api_key: 'secret' },
  })
})
it('saves a credential for its model through the model endpoint', async () => {
  const user = userEvent.setup()
  renderModal({
    type: 'model-credential',
    provider: createCredentialProvider(),
    model: customModel,
  })
  await fill(user)
  await user.click(await screen.findByRole('button', { name: 'common.operation.save' }))
  await waitFor(() =>
    expect(requests.model).toHaveBeenCalledExactlyOnceWith({
      params: { provider: 'openai' },
      body: {
        credentials: { api_key: 'secret', __model_name: 'gpt-4', __model_type: 'llm' },
        name: 'My credential',
        ...customModel,
      },
    }),
  )
  expect(requests.provider).not.toHaveBeenCalled()
})
it('validates the model name as well as credentials before adding a custom model', async () => {
  const user = userEvent.setup()
  renderModal({ type: 'new-model', provider: createCredentialProvider() })
  await fill(user)
  await user.click(screen.getByRole('button', { name: 'common.operation.add' }))
  expect(requests.model).not.toHaveBeenCalled()
  await user.type(screen.getByRole('textbox', { name: /Model/ }), 'custom-model')
  await user.click(screen.getByRole('combobox', { name: 'Model Type' }))
  await user.click(screen.getByRole('option', { name: 'LLM' }))
  await user.click(screen.getByRole('button', { name: 'common.operation.add' }))
  await waitFor(() =>
    expect(requests.model).toHaveBeenCalledWith({
      params: { provider: 'openai' },
      body: expect.objectContaining({
        model: 'custom-model',
        model_type: 'llm',
        credentials: { api_key: 'secret', __model_name: 'custom-model', __model_type: 'llm' },
        name: 'My credential',
      }),
    }),
  )
})
async function renderProtocolModal(provider: string) {
  renderModal({
    type: 'provider-credential',
    provider: createCredentialProvider({
      provider,
      provider_credential_schema: {
        credential_form_schemas: [
          {
            name: 'api_protocol',
            variable: 'api_protocol',
            label: { en_US: 'Protocol', zh_Hans: 'Protocol' },
            type: FormTypeEnum.select,
            required: false,
            show_on: [],
            options: [],
          },
        ],
      },
    }),
  })
  await screen.findByRole('button', { name: 'common.operation.save' })
}

it.each(['openai', 'langgenius/openai/openai'])(
  'shows Responses API guidance for official OpenAI provider %s',
  async (provider) => {
    await renderProtocolModal(provider)
    expect(
      screen.getByText('modelProvider.modelProvider.auth.openAIResponsesAPITip'),
    ).toBeInTheDocument()
  },
)

it('hides Responses API guidance for Azure OpenAI providers', async () => {
  await renderProtocolModal('langgenius/azure_openai/azure_openai')
  expect(
    screen.queryByText('modelProvider.modelProvider.auth.openAIResponsesAPITip'),
  ).not.toBeInTheDocument()
})

it('shows visible field labels as a skeleton without mounting form inputs while saved credentials load', async () => {
  const pending = createDeferred<{ credentials: Record<string, string> }>()
  requests.providerGet.mockReturnValueOnce(pending.promise)

  renderModal({
    type: 'provider-credential',
    credential,
    provider: createCredentialProvider({
      provider_credential_schema: {
        credential_form_schemas: [
          {
            name: 'mode',
            variable: 'mode',
            label: { en_US: 'Mode', zh_Hans: 'Mode' },
            type: FormTypeEnum.select,
            required: true,
            default: 'cloud',
            show_on: [],
            options: [
              { label: { en_US: 'Cloud', zh_Hans: 'Cloud' }, value: 'cloud', show_on: [] },
              {
                label: { en_US: 'Self-hosted', zh_Hans: 'Self-hosted' },
                value: 'local',
                show_on: [],
              },
            ],
          },
          {
            name: 'api_key',
            variable: 'api_key',
            label: { en_US: 'Cloud API key', zh_Hans: 'Cloud API key' },
            type: FormTypeEnum.secretInput,
            required: true,
            show_on: [{ variable: 'mode', value: 'cloud' }],
          },
          {
            name: 'local_endpoint',
            variable: 'local_endpoint',
            label: { en_US: 'Local endpoint', zh_Hans: 'Local endpoint' },
            type: FormTypeEnum.textInput,
            required: false,
            show_on: [{ variable: 'mode', value: 'local' }],
          },
        ],
      },
    }),
  })

  const status = await screen.findByRole('status', { name: 'common.loading' })
  expect(within(status).getByText('plugin.auth.authorizationName')).toBeInTheDocument()
  expect(within(status).getByText('Mode')).toBeInTheDocument()
  expect(within(status).getByText('Cloud API key')).toBeInTheDocument()
  expect(within(status).queryByText('Local endpoint')).not.toBeInTheDocument()
  expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'common.operation.save' })).toBeDisabled()

  await act(async () => {
    pending.resolve({ credentials: { mode: 'cloud', api_key: 'masked' } })
  })

  expect(await screen.findByRole('textbox', { name: /authorizationName/ })).toHaveValue('Key 1')
  expect(screen.queryByRole('status', { name: 'common.loading' })).not.toBeInTheDocument()
})

it('shows a skeleton without a spinner while loading existing credentials for adding a custom model', async () => {
  const pending = createDeferred<{
    credentials: Record<string, string>
    available_credentials: Array<typeof credential>
  }>()
  requests.modelGet.mockReturnValueOnce(pending.promise)

  renderModal({ type: 'known-model', provider: createCredentialProvider(), model: customModel })

  expect(await screen.findByRole('status', { name: 'common.loading' })).toBeInTheDocument()
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /selectModelCredential/ })).not.toBeInTheDocument()

  await act(async () => {
    pending.resolve({ credentials: {}, available_credentials: [credential] })
  })

  expect(await screen.findByRole('button', { name: /selectModelCredential/ })).toBeEnabled()
  expect(screen.queryByRole('status', { name: 'common.loading' })).not.toBeInTheDocument()
})

const press = async (user: ReturnType<typeof userEvent.setup>, name: string | RegExp) =>
  user.click(await screen.findByRole('button', { name }))

it('adds a model with a new credential for that model, and says so', async () => {
  const success = vi.spyOn(toast, 'success').mockReturnValue('')
  const user = userEvent.setup()
  renderModal({ type: 'known-model', provider: createCredentialProvider(), model: customModel })
  await press(user, /selectModelCredential/)
  await press(user, /addNewModelCredential/)
  await fill(user)
  await press(user, 'common.operation.add')
  await waitFor(() =>
    expect(requests.model).toHaveBeenCalledExactlyOnceWith({
      params: { provider: 'openai' },
      body: {
        ...customModel,
        name: 'My credential',
        credentials: { api_key: 'secret', __model_name: 'gpt-4', __model_type: 'llm' },
      },
    }),
  )
  await waitFor(() =>
    expect(success).toHaveBeenCalledExactlyOnceWith('modelProvider.modelProvider.auth.modelAdded'),
  )
})

it('says that a new credential was saved and shows the provider’s models', async () => {
  const success = vi.spyOn(toast, 'success').mockReturnValue('')
  const user = userEvent.setup()
  renderModal()
  await fill(user)
  expect(screen.queryByText('Models of OpenAI')).not.toBeInTheDocument()
  await press(user, 'common.operation.save')
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(screen.getByText('Models of OpenAI')).toBeInTheDocument()
  expect(success).toHaveBeenCalledExactlyOnceWith(
    'modelProvider.modelProvider.auth.credentialSaved',
  )
})

it('says that an edit was saved and leaves the provider’s models collapsed', async () => {
  const success = vi.spyOn(toast, 'success').mockReturnValue('')
  requests.providerGet.mockResolvedValue({ credentials: { api_key: 'masked' } })
  const user = userEvent.setup()
  renderModal({ type: 'provider-credential', provider: createCredentialProvider(), credential })
  await screen.findByLabelText(/API key/)
  await press(user, 'common.operation.save')
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(success).toHaveBeenCalledExactlyOnceWith(
    'modelProvider.modelProvider.auth.credentialSaved',
  )
  expect(screen.queryByText('Models of OpenAI')).not.toBeInTheDocument()
})

it('offers a retry instead of an editable form when the saved credential fails to load', async () => {
  requests.providerGet
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce({ credentials: { api_key: 'masked' } })
  const user = userEvent.setup()
  renderModal({ type: 'provider-credential', provider: createCredentialProvider(), credential })
  expect(await screen.findByRole('alert')).toBeInTheDocument()
  expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'common.operation.save' })).toBeDisabled()
  await press(user, 'common.operation.retry')
  expect(await screen.findByLabelText(/API key/)).toHaveValue('masked')
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

// The model lists belong to another cache domain than the credentials.
it.each<{
  write: string
  payload: CredentialDialogPayload
  act: (user: ReturnType<typeof userEvent.setup>) => Promise<void>
}>([
  {
    write: 'a save',
    payload: { type: 'provider-credential', provider: createCredentialProvider() },
    act: async (user) => {
      await fill(user)
      await press(user, 'common.operation.save')
    },
  },
  {
    write: 'a deletion',
    payload: { type: 'provider-credential', provider: createCredentialProvider(), credential },
    act: async (user) => {
      await press(user, 'common.operation.remove')
      await press(user, 'common.operation.confirm')
    },
  },
  {
    write: 'an activation',
    payload: { type: 'known-model', provider: createCredentialProvider(), model: customModel },
    act: async (user) => {
      await press(user, /selectModelCredential/)
      await press(user, 'Key 1')
      await press(user, 'common.operation.add')
    },
  },
])('refreshes the model lists after $write', async ({ payload, act }) => {
  requests.providerGet.mockResolvedValue({ credentials: { api_key: 'masked' } })
  requests.modelGet.mockResolvedValue({ credentials: {}, available_credentials: [credential] })
  const user = userEvent.setup()
  const { queryClient } = renderModal(payload)
  const key = consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryKey({
    input: { params: { model_type: ModelTypeEnum.textGeneration } },
  })
  queryClient.setQueryData(key, { data: [] })
  await act(user)
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  await waitFor(() => expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true))
})

it('keeps the saved key when an edit to it is undone and its mask changes on the server', async () => {
  requests.providerGet.mockResolvedValue({ credentials: { api_key: 'ab****yz' } })
  const user = userEvent.setup()
  const { queryClient } = renderModal({
    type: 'provider-credential',
    provider: createCredentialProvider(),
    credential,
  })
  const name = await screen.findByRole('textbox', { name: /authorizationName/ })
  await user.clear(name)
  await user.type(name, 'Renamed')
  const key = screen.getByLabelText(/API key/)
  await user.type(key, 'x{Backspace}')
  requests.providerGet.mockResolvedValue({ credentials: { api_key: 'cd****wx' } })
  await act(() =>
    queryClient.invalidateQueries({
      queryKey: consoleQuery.workspaces.current.modelProviders.byProvider.credentials.get.key(),
    }),
  )
  expect(requests.providerGet).toHaveBeenCalledTimes(2)
  expect(key).toHaveValue('ab****yz')
  await press(user, 'common.operation.save')
  await waitFor(() =>
    expect(requests.providerPut).toHaveBeenCalledExactlyOnceWith({
      params: { provider: 'openai' },
      body: {
        credential_id: credential.credential_id,
        name: 'Renamed',
        credentials: { api_key: '[__HIDDEN__]' },
      },
    }),
  )
})

it('starts editing from a read made after opening, not from an earlier one', async () => {
  const user = userEvent.setup()
  const queryClient = createConsoleQueryClient({ invalidation: createMutationInvalidation() })
  const { credentials } = consoleQuery.workspaces.current.modelProviders.byProvider
  // A refresh still running for the closed dialog keeps the earlier read in the cache.
  const refresh = createDeferred<{ credentials: Record<string, string> }>()
  const options = credentials.get.queryOptions({
    input: { params: { provider: 'openai' }, query: { credential_id: credential.credential_id } },
  })
  // Renders the read's failure in the same update as the form.
  function ReadStatus() {
    return useQuery({ ...options, enabled: false }).isError ? <p>Read failed</p> : null
  }
  renderCredentialComponent(<ReadStatus />, { queryClient })
  act(() => {
    queryClient.setQueryData(options.queryKey, { credentials: { api_key: 'stale-mask' } })
  })
  requests.providerGet.mockReturnValueOnce(refresh.promise)
  act(() =>
    modelCredentialDialog.openWithPayload({
      type: 'provider-credential',
      provider: createCredentialProvider(),
      credential,
    }),
  )
  expect(await screen.findByRole('status', { name: 'common.loading' })).toBeInTheDocument()
  expect(screen.queryByLabelText(/API key/)).not.toBeInTheDocument()
  await act(async () => refresh.resolve({ credentials: { api_key: 'current-mask' } }))
  expect(await screen.findByLabelText(/API key/)).toHaveValue('current-mask')

  requests.providerGet.mockRejectedValueOnce(new Error('offline'))
  await act(() => queryClient.invalidateQueries({ queryKey: options.queryKey }))
  expect(await screen.findByText('Read failed')).toBeInTheDocument()
  expect(screen.getByLabelText(/API key/)).toHaveValue('current-mask')
  await press(user, 'common.operation.cancel')
})
