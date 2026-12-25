import type { CredentialDialogPayload } from '../handle'
import { onlineManager } from '@tanstack/react-query'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, networkError, setupFakeApi } from '@/test/fake-api'
import {
  createCredentialProvider,
  credential,
  customModel,
} from '../../__tests__/credential-test-env'
import { FormTypeEnum } from '../../declarations'
import { ModelCredentialDialog } from '../dialog'
import { modelCredentialDialog } from '../handle'

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        modelProviders: {
          byProvider: {
            credentials: {
              get: () => ({ credentials: { api_key: 'masked' } }),
              post: () => ({ result: 'success' }),
              put: () => ({ result: 'success' }),
              delete: async () => {},
            },
            models: {
              credentials: {
                delete: async () => {},
                get: () => ({
                  credentials: { api_key: 'masked' },
                  available_credentials: [credential],
                  load_balancing: { enabled: false, effective_enabled: false, configs: [] },
                }),
                post: () => ({ result: 'success' }),
                put: () => ({ result: 'success' }),
                switch: { post: () => ({ result: 'success' }) },
              },
            },
          },
        },
      },
    },
  },
}))

const providerCredential = () =>
  ({ type: 'provider-credential', provider: createCredentialProvider() }) as const

async function setup(payload: CredentialDialogPayload = providerCredential()) {
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    // Failed saves are reported by the app's mutation cache.
    queryClient: createConsoleQueryClient({ caches: createErrorToastCaches() }),
    workspacePermissionKeys: ['credential.use', 'credential.create', 'credential.manage'],
  })
  seedModelProviderQueries(queryClient)
  const screen = await render(
    <Wrapper>
      <button type="button" onClick={() => modelCredentialDialog.openWithPayload(payload)}>
        Open credentials
      </button>
      <ModelCredentialDialog />
      <AppToaster />
    </Wrapper>,
  )
  await screen.getByRole('button', { name: 'Open credentials' }).click()
  return screen
}

it.each([
  {
    failure: 'a network failure',
    error: networkError,
    message: /^requestErrors\.generic\.network$/,
  },
  {
    failure: 'a 502 response',
    error: () => apiError({ status: 502, code: 'BAD_GATEWAY', message: 'Bad gateway' }),
    message: /^Bad gateway$/,
  },
  {
    failure: 'a 502 response without a message',
    error: () => apiError({ status: 502, code: 'BAD_GATEWAY', message: ' ' }),
    message: /^requestErrors\.generic\.server$/,
  },
])(
  'explains $failure inside the form, which keeps the draft for a retry',
  async ({ error, message }) => {
    const failed = createDeferred<{ result: string }>()
    fake.console.workspaces.current.modelProviders.byProvider.credentials.post
      .mockReturnValueOnce(failed.promise)
      .mockResolvedValueOnce({ result: 'success' })
    const onSave = vi.fn()
    const screen = await setup({ ...providerCredential(), onSave })
    const key = screen.getByLabelText(/API key/)
    const save = screen.getByRole('button', { name: 'common.operation.save' })
    onlineManager.setOnline(false)
    onTestFinished(() => onlineManager.setOnline(true))
    await key.fill('draft-key')
    await userEvent.keyboard('{Enter}')
    await expect.element(save).toBeDisabled()
    await expect
      .element(screen.getByRole('button', { name: 'common.operation.close' }))
      .toBeDisabled()
    await expect
      .element(screen.getByRole('button', { name: 'common.operation.cancel' }))
      .toBeDisabled()
    await expect
      .poll(() => fake.console.workspaces.current.modelProviders.byProvider.credentials.post)
      .toHaveBeenCalledOnce()
    // Another Enter must not submit twice.
    await userEvent.keyboard('{Enter}')
    failed.reject(error())
    const dialog = screen.getByRole('dialog', { name: /modelProvider/ })
    await expect.element(dialog.getByRole('alert')).toMatchTextContent(message)
    // The form is the only place that reports it.
    expect(
      screen.getByText(/^(Bad gateway|requestErrors\.|common\.api\.)/).elements(),
    ).toHaveLength(1)
    expect(
      fake.console.workspaces.current.modelProviders.byProvider.credentials.post,
    ).toHaveBeenCalledOnce()
    await expect
      .element(screen.getByRole('button', { name: 'common.operation.close' }))
      .toBeEnabled()
    await expect.element(key).toHaveFocus()
    await expect.element(key).toHaveValue('draft-key')
    expect(onSave).not.toHaveBeenCalled()
    onlineManager.setOnline(true)
    await save.click()
    await expect
      .element(screen.getByRole('dialog', { name: /modelProvider/ }))
      .not.toBeInTheDocument()
    expect(onSave).toHaveBeenCalledTimes(1)
  },
)

it('submits the custom model and key together with Enter and focuses the first missing field', async () => {
  const screen = await setup({
    type: 'new-model',
    provider: createCredentialProvider(),
  })
  const name = screen.getByRole('textbox', { name: /Model/ })
  await screen.getByLabelText(/API key/).fill('secret')
  await userEvent.keyboard('{Enter}')
  await expect.element(name).toHaveFocus()
  expect(
    fake.console.workspaces.current.modelProviders.byProvider.models.credentials.post,
  ).not.toHaveBeenCalled()
  await screen.getByRole('combobox', { name: 'Model Type' }).click()
  await screen.getByRole('option', { name: 'LLM' }).click()
  await name.click()
  await name.fill('custom-model')
  await expect.element(name).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect
    .element(screen.getByRole('dialog', { name: /modelProvider/ }))
    .not.toBeInTheDocument()
  expect(
    fake.console.workspaces.current.modelProviders.byProvider.models.credentials.post,
  ).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      params: { provider: 'openai' },
      body: expect.objectContaining({
        model: 'custom-model',
        model_type: 'llm',
        credentials: expect.objectContaining({ api_key: 'secret' }),
      }),
    }),
  )
})

it('keeps the replacement credential draft when an earlier request succeeds', async () => {
  const pending = createDeferred<{ result: string }>()
  fake.console.workspaces.current.modelProviders.byProvider.credentials.post.mockReturnValueOnce(
    pending.promise,
  )
  const onSave = vi.fn()
  const screen = await setup({ ...providerCredential(), onSave })
  const key = screen.getByLabelText(/API key/)
  await key.fill('first-key')
  const save = screen.getByRole('button', { name: 'common.operation.save' })
  await save.click()
  await expect.element(save).toBeDisabled()
  modelCredentialDialog.close()
  await expect
    .element(screen.getByRole('dialog', { name: /modelProvider/ }))
    .not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'Open credentials' }).click()
  await key.fill('second-key')
  pending.resolve({ result: 'success' })
  await expect
    .poll(() => onSave.mock.calls)
    .toEqual([[undefined, expect.objectContaining({ credentials: { api_key: 'first-key' } })]])
  await expect.element(key).toHaveValue('second-key')
  await expect.element(screen.getByRole('dialog', { name: /modelProvider/ })).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect
    .element(screen.getByRole('dialog', { name: /modelProvider/ }))
    .not.toBeInTheDocument()
})

it('leaves the new dialog host open when a save from the previous host completes', async () => {
  const pending = createDeferred<{ result: string }>()
  fake.console.workspaces.current.modelProviders.byProvider.credentials.post.mockReturnValueOnce(
    pending.promise,
  )
  const onSave = vi.fn()
  const previous = await setup({ ...providerCredential(), onSave })
  await previous.getByLabelText(/API key/).fill('first-key')
  const save = previous.getByRole('button', { name: 'common.operation.save' })
  await save.click()
  await expect.element(save).toBeDisabled()
  await previous.unmount()

  const current = await setup()
  const key = current.getByLabelText(/API key/)
  await key.fill('second-key')
  pending.resolve({ result: 'success' })
  await expect.poll(() => onSave.mock.calls.length).toBe(1)
  await expect.element(key).toHaveValue('second-key')
})

it('starts an empty form when another provider replaces the open one', async () => {
  const screen = await setup()
  const key = screen.getByLabelText(/API key/)
  await key.fill('key-for-the-first-provider')
  modelCredentialDialog.openWithPayload({
    type: 'provider-credential',
    provider: createCredentialProvider({ provider: 'second-provider' }),
  })
  await expect.element(key).toHaveValue('')
})

it('keeps an existing credential selected when activation fails and closes after a successful retry', async () => {
  fake.console.workspaces.current.modelProviders.byProvider.models.credentials.switch.post
    .mockRejectedValueOnce(
      apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'Activation failed' }),
    )
    .mockResolvedValueOnce({ result: 'success' })
  const screen = await setup({
    type: 'known-model',
    provider: createCredentialProvider(),
    model: customModel,
  })
  await screen.getByRole('button', { name: /selectModelCredential/ }).click()
  await screen.getByRole('button', { name: 'Key 1' }).click()
  const add = screen.getByRole('button', { name: 'common.operation.add' })
  await add.click()
  await expect
    .poll(
      () =>
        fake.console.workspaces.current.modelProviders.byProvider.models.credentials.switch.post
          .mock.calls.length,
    )
    .toBe(1)
  await expect.element(screen.getByRole('button', { name: 'Key 1' })).toBeVisible()
  await add.click()
  await expect
    .element(screen.getByRole('dialog', { name: /modelProvider/ }))
    .not.toBeInTheDocument()
  expect(
    fake.console.workspaces.current.modelProviders.byProvider.models.credentials.switch.post,
  ).toHaveBeenCalledTimes(2)
})

it('removes a model credential through its own endpoint and closes the dialog', async () => {
  const screen = await setup({
    type: 'model-credential',
    provider: createCredentialProvider(),
    model: customModel,
    credential,
  })
  await screen.getByRole('button', { name: 'common.operation.remove' }).click()
  await screen.getByRole('button', { name: 'common.operation.confirm' }).click()
  await expect
    .element(screen.getByRole('dialog', { name: /modelProvider/ }))
    .not.toBeInTheDocument()
  expect(
    fake.console.workspaces.current.modelProviders.byProvider.models.credentials.delete,
  ).toHaveBeenCalledExactlyOnceWith({
    params: { provider: 'openai' },
    query: { ...customModel, credential_id: credential.credential_id },
  })
})

it('keeps deletion confirmation pending, then allows retry after a failure', async () => {
  const failed = createDeferred()
  fake.console.workspaces.current.modelProviders.byProvider.credentials.delete
    .mockReturnValueOnce(failed.promise)
    .mockResolvedValueOnce(undefined)
  const screen = await setup({ ...providerCredential(), credential })
  await screen.getByRole('button', { name: 'common.operation.remove' }).click()
  const confirm = screen.getByRole('button', { name: 'common.operation.confirm' })
  await confirm.click()
  await expect.element(confirm).toBeDisabled()
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('alertdialog')).toBeVisible()
  await expect
    .poll(() => fake.console.workspaces.current.modelProviders.byProvider.credentials.delete)
    .toHaveBeenCalledOnce()
  failed.reject(apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'Delete failed' }))
  await expect.element(confirm).toBeEnabled()
  await confirm.click()
  await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('dialog', { name: /modelProvider/ }))
    .not.toBeInTheDocument()
  expect(
    fake.console.workspaces.current.modelProviders.byProvider.credentials.delete,
  ).toHaveBeenCalledTimes(2)
})

const providers = () => fake.console.workspaces.current.modelProviders.byProvider
type Screen = Awaited<ReturnType<typeof setup>>
const saveKey = async (screen: Screen) => {
  await screen.getByLabelText(/API key/).fill('secret')
  await screen.getByRole('button', { name: 'common.operation.save' }).click()
}

it.each<{
  submission: string
  hold: (response: Promise<{ result: string }>) => void
  payload: CredentialDialogPayload
  submit: (screen: Screen) => Promise<void>
  button: string
}>([
  {
    submission: 'a new provider credential',
    hold: (response) => providers().credentials.post.mockReturnValueOnce(response),
    payload: providerCredential(),
    submit: saveKey,
    button: 'common.operation.save',
  },
  {
    submission: 'an edited provider credential',
    hold: (response) => providers().credentials.put.mockReturnValueOnce(response),
    payload: { ...providerCredential(), credential },
    submit: saveKey,
    button: 'common.operation.save',
  },
  {
    submission: 'a new model credential',
    hold: (response) => providers().models.credentials.post.mockReturnValueOnce(response),
    payload: { type: 'model-credential', provider: createCredentialProvider(), model: customModel },
    submit: saveKey,
    button: 'common.operation.save',
  },
  {
    submission: 'an edited model credential',
    hold: (response) => providers().models.credentials.put.mockReturnValueOnce(response),
    payload: {
      type: 'model-credential',
      provider: createCredentialProvider(),
      model: customModel,
      credential,
    },
    submit: saveKey,
    button: 'common.operation.save',
  },
  {
    submission: 'an activated credential',
    hold: (response) => providers().models.credentials.switch.post.mockReturnValueOnce(response),
    payload: { type: 'known-model', provider: createCredentialProvider(), model: customModel },
    submit: async (screen) => {
      await screen.getByRole('button', { name: /selectModelCredential/ }).click()
      await screen.getByRole('button', { name: 'Key 1' }).click()
      await screen.getByRole('button', { name: 'common.operation.add' }).click()
    },
    button: 'common.operation.add',
  },
])(
  'stays open and keeps focus while $submission is pending, then closes',
  async ({ hold, payload, submit, button }) => {
    const pending = createDeferred<{ result: string }>()
    hold(pending.promise)
    const screen = await setup(payload)
    await submit(screen)
    await expect
      .element(screen.getByRole('button', { name: 'common.operation.cancel' }))
      .toBeDisabled()
    await expect.element(screen.getByRole('button', { name: button })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    await expect.element(screen.getByRole('button', { name: button })).toHaveFocus()
    await expect.element(screen.getByRole('dialog', { name: /modelProvider/ })).toBeVisible()
    pending.resolve({ result: 'success' })
    await expect
      .element(screen.getByRole('dialog', { name: /modelProvider/ }))
      .not.toBeInTheDocument()
    await expect.element(screen.getByRole('button', { name: 'Open credentials' })).toHaveFocus()
  },
)

it('asks for a credential when a known model is submitted without one', async () => {
  const screen = await setup({
    type: 'known-model',
    provider: createCredentialProvider(),
    model: customModel,
  })
  const selector = screen.getByRole('button', { name: /selectModelCredential/ })
  await expect.element(selector).not.toHaveAccessibleDescription()
  await screen.getByRole('button', { name: 'common.operation.add' }).click()
  await expect.element(selector).toHaveFocus()
  await expect.element(selector).toBeInvalid()
  await expect.element(selector).toHaveAccessibleDescription(/selectModelCredential/)
  expect(providers().models.credentials.switch.post).not.toHaveBeenCalled()
  await selector.click()
  await screen.getByRole('button', { name: 'Key 1' }).click()
  await expect.element(screen.getByRole('button', { name: 'Key 1' })).toBeValid()
})

it('shows why a long form was rejected without scrolling', async () => {
  await page.viewport(414, 420)
  providers().models.credentials.post.mockRejectedValueOnce(
    apiError({ status: 400, code: 'invalid_param', message: 'Invalid API key' }),
  )
  const screen = await setup({
    type: 'model-credential',
    provider: createCredentialProvider({
      model_credential_schema: {
        model: createCredentialProvider().model_credential_schema!.model,
        credential_form_schemas: ['API key', 'Endpoint', 'Region', 'Project', 'Proxy'].map(
          (label) => ({
            name: label,
            variable: label,
            label: { en_US: label, zh_Hans: label },
            type: FormTypeEnum.textInput,
            required: false,
            show_on: [],
          }),
        ),
      },
    }),
    model: customModel,
  })
  await screen.getByLabelText('API key').fill('wrong')
  await userEvent.keyboard('{Enter}')
  // The last field stays scrolled away, so the message is not at the end of the form.
  await expect.element(screen.getByRole('alert')).toBeInViewport({ ratio: 1 })
  await expect.element(screen.getByLabelText('Proxy')).not.toBeInViewport()
})

it('forgets a rejected submission when another credential is chosen', async () => {
  providers().models.credentials.post.mockRejectedValueOnce(
    apiError({ status: 400, code: 'invalid_param', message: 'Invalid API key' }),
  )
  const screen = await setup({
    type: 'known-model',
    provider: createCredentialProvider(),
    model: customModel,
  })
  await screen.getByRole('button', { name: /selectModelCredential/ }).click()
  await screen.getByRole('button', { name: /addNewModelCredential/ }).click()
  await screen.getByLabelText(/API key/).fill('wrong')
  await userEvent.keyboard('{Enter}')
  await expect.element(screen.getByRole('alert')).toHaveTextContent('Invalid API key')
  await screen.getByRole('button', { name: /addNewModelCredential/ }).click()
  await screen.getByRole('button', { name: 'Key 1' }).click()
  await screen.getByRole('button', { name: 'Key 1' }).click()
  await screen.getByRole('button', { name: /addNewModelCredential/ }).click()
  await expect.element(screen.getByLabelText(/API key/)).toHaveValue('')
  await expect.element(screen.getByRole('alert')).not.toBeInTheDocument()
})
