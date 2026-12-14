import type { CustomModel } from '../../../declarations'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createTestQueryClient } from '@/test/query-client'
import { ModelTypeEnum } from '../../../declarations'
import { useAuthService, useGetCredential } from '../use-auth-service'

const mocks = vi.hoisted(() => ({
  providerCredentialOptions: vi.fn(),
  modelCredentialOptions: vi.fn(),
  addProviderCredential: vi.fn(),
  editProviderCredential: vi.fn(),
  deleteProviderCredential: vi.fn(),
  switchProviderCredential: vi.fn(),
  addModelCredential: vi.fn(),
  editModelCredential: vi.fn(),
  deleteModelCredential: vi.fn(),
  switchModelCredential: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.modelProviders.byProvider.credentials.get':
        mocks.providerCredentialOptions,
      'workspaces.current.modelProviders.byProvider.models.credentials.get':
        mocks.modelCredentialOptions,
      'workspaces.current.modelProviders.byProvider.credentials.post': mocks.addProviderCredential,
      'workspaces.current.modelProviders.byProvider.credentials.put': mocks.editProviderCredential,
      'workspaces.current.modelProviders.byProvider.credentials.delete':
        mocks.deleteProviderCredential,
      'workspaces.current.modelProviders.byProvider.credentials.switch.post':
        mocks.switchProviderCredential,
      'workspaces.current.modelProviders.byProvider.models.credentials.post':
        mocks.addModelCredential,
      'workspaces.current.modelProviders.byProvider.models.credentials.put':
        mocks.editModelCredential,
      'workspaces.current.modelProviders.byProvider.models.credentials.delete':
        mocks.deleteModelCredential,
      'workspaces.current.modelProviders.byProvider.models.credentials.switch.post':
        mocks.switchModelCredential,
    }),
  }
})

// The services are selected at runtime, so call sites pass a payload of either shape.
type CredentialService = (payload: unknown) => Promise<unknown>

describe('useAuthService hooks', () => {
  let queryClient: QueryClient
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
  const model: CustomModel = { model: 'gpt-4', model_type: ModelTypeEnum.textGeneration }

  beforeEach(() => {
    mocks.providerCredentialOptions.mockResolvedValue({ credentials: { api_key: 'provider-key' } })
    mocks.modelCredentialOptions.mockResolvedValue({ credentials: { api_key: 'model-key' } })
    queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  })

  it('fetches a provider credential only after its id is supplied', async () => {
    const { result, rerender } = renderHook(
      ({ id }: { id?: string }) => useGetCredential('openai', false, id),
      { wrapper, initialProps: {} },
    )
    expect(result.current.fetchStatus).toBe('idle')
    expect(mocks.providerCredentialOptions).not.toHaveBeenCalled()
    rerender({ id: 'cred-123' })
    await waitFor(() =>
      expect(result.current.data).toEqual({ credentials: { api_key: 'provider-key' } }),
    )
    expect(mocks.providerCredentialOptions).toHaveBeenCalledWith({
      params: { provider: 'openai' },
      query: { credential_id: 'cred-123' },
    })
    expect(mocks.modelCredentialOptions).not.toHaveBeenCalled()
  })

  it('fetches model credentials only after the model is supplied and retains model-specific query fields', async () => {
    const { result, rerender } = renderHook(
      ({ selected }: { selected?: CustomModel }) =>
        useGetCredential('openai', true, 'cred-123', selected, 'custom-model'),
      { wrapper, initialProps: {} },
    )
    expect(result.current.fetchStatus).toBe('idle')
    expect(mocks.modelCredentialOptions).not.toHaveBeenCalled()
    rerender({ selected: model })
    await waitFor(() =>
      expect(result.current.data).toEqual({ credentials: { api_key: 'model-key' } }),
    )
    expect(mocks.modelCredentialOptions).toHaveBeenCalledWith({
      params: { provider: 'openai' },
      query: {
        model: 'gpt-4',
        model_type: ModelTypeEnum.textGeneration,
        config_from: 'custom-model',
        credential_id: 'cred-123',
      },
    })
    expect(mocks.providerCredentialOptions).not.toHaveBeenCalled()
  })

  it('should send provider credential changes to the provider endpoints', async () => {
    const { result } = renderHook(() => useAuthService('openai'), { wrapper })
    const credential = { credential_id: 'cred-1', name: 'Main', credentials: { key: 'v' } }

    await act(async () => {
      await (result.current.getAddCredentialService(false) as CredentialService)(credential)
      await (result.current.getEditCredentialService(false) as CredentialService)(credential)
      await (result.current.getDeleteCredentialService(false) as CredentialService)({
        credential_id: 'cred-1',
      })
      await (result.current.getActiveCredentialService(false) as CredentialService)({
        credential_id: 'cred-1',
      })
    })

    const params = { provider: 'openai' }
    expect(mocks.addProviderCredential).toHaveBeenCalledWith({ params, body: credential })
    expect(mocks.editProviderCredential).toHaveBeenCalledWith({ params, body: credential })
    expect(mocks.deleteProviderCredential).toHaveBeenCalledWith({
      params,
      body: { credential_id: 'cred-1' },
    })
    expect(mocks.switchProviderCredential).toHaveBeenCalledWith({
      params,
      body: { credential_id: 'cred-1' },
    })
  })

  it('should send model credential changes to the model endpoints', async () => {
    const { result } = renderHook(() => useAuthService('openai'), { wrapper })
    const credential = { ...model, credential_id: 'cred-1', credentials: { key: 'v' } }
    const ref = { ...model, credential_id: 'cred-1' }

    await act(async () => {
      await (result.current.getAddCredentialService(true) as CredentialService)(credential)
      await (result.current.getEditCredentialService(true) as CredentialService)(credential)
      await (result.current.getDeleteCredentialService(true) as CredentialService)(ref)
      await (result.current.getActiveCredentialService(true) as CredentialService)(ref)
    })

    const params = { provider: 'openai' }
    expect(mocks.addModelCredential).toHaveBeenCalledWith({ params, body: credential })
    expect(mocks.editModelCredential).toHaveBeenCalledWith({ params, body: credential })
    // The model credential delete endpoint takes its fields as query parameters.
    expect(mocks.deleteModelCredential).toHaveBeenCalledWith({ params, query: ref })
    expect(mocks.switchModelCredential).toHaveBeenCalledWith({ params, body: ref })
  })

  it('should refresh the model provider domain after a credential write', async () => {
    queryClient = createTestQueryClient(undefined, { invalidation: createMutationInvalidation() })
    const providers = consoleQuery.workspaces.current.modelProviders.get.queryKey({ input: {} })
    const modelList = consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryKey({
      input: { params: { model_type: ModelTypeEnum.textGeneration } },
    })
    for (const key of [providers, modelList]) queryClient.setQueryData(key, { data: [] })
    const { result } = renderHook(() => useAuthService('openai'), { wrapper })

    await act(async () => {
      await (result.current.getAddCredentialService(false) as CredentialService)({
        name: 'Main',
        credentials: { key: 'v' },
      })
    })

    expect(queryClient.getQueryState(providers)?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(modelList)?.isInvalidated).toBe(false)
  })
})
