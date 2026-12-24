import type { ModelCredentialResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ModelItem } from '../../declarations'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import {
  createProviderResponseFixture,
  createProviderSummaryFixture,
} from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { ConfigurationMethodEnum, ModelStatusEnum, ModelTypeEnum } from '../../declarations'
import { ModelCredentialDialog } from '../../model-modal/dialog'
import ModelList from '../model-list'

const provider = 'langgenius/openai/openai'

const createSettings = (model: string, names = [`${model} key`]): ModelCredentialResponse => ({
  credentials: {},
  load_balancing: { enabled: false, configs: [] },
  current_credential_id: names[0] ?? null,
  current_credential_name: names[0] ?? null,
  available_credentials: names.map((name) => ({ credential_id: name, credential_name: name })),
})

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        modelProviders: {
          get: () => ({ data: [createProviderResponseFixture({ provider })] }),
          byProvider: {
            models: {
              credentials: {
                get: ({ query }) => createSettings(query.model),
                delete: async () => {},
                post: () => ({ result: 'success' }),
              },
              post: () => ({ result: 'success' }),
            },
          },
        },
      },
    },
  },
})

const createModel = (
  model: string,
  fetch_from: ModelItem['fetch_from'] = ConfigurationMethodEnum.predefinedModel,
): ModelItem => ({
  model,
  label: { en_US: model, zh_Hans: model },
  model_type: ModelTypeEnum.textGeneration,
  fetch_from,
  status: ModelStatusEnum.active,
  model_properties: {},
  load_balancing_enabled: false,
})

async function setup(models = ['gpt-4', 'gpt-5'].map((model) => createModel(model))) {
  const onChange = vi.fn()
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    features: { model_load_balancing_enabled: true },
    workspacePermissionKeys: [
      'plugin.model_config',
      'credential.use',
      'credential.create',
      'credential.manage',
    ],
  })
  const screen = await render(
    <NuqsTestingAdapter>
      <Wrapper>
        <ModelList
          provider={createProviderSummaryFixture({
            provider,
            icon_small: { en_US: 'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg"/>' },
          })}
          models={models}
          onCollapse={() => {}}
          onChange={onChange}
        />
        <ModelCredentialDialog />
      </Wrapper>
    </NuqsTestingAdapter>,
  )
  const dialog = screen.getByRole('dialog', { name: /configModel/ })
  return { screen, dialog, onChange }
}
type Screen = Awaited<ReturnType<typeof setup>>['screen']

const configure = (screen: Screen, index: number) =>
  screen.getByRole('button', { name: 'common.operation.config' }).nth(index)

async function openByKeyboard(screen: Screen) {
  // The button sits before the switch of its row, and shows once focus is in that row.
  await userEvent.tab()
  await userEvent.tab()
  const trigger = configure(screen, 0)
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveStyle({ opacity: '1' })
  await userEvent.keyboard('{Enter}')
  return trigger
}

it('opens from the keyboard and returns focus to the button of the model', async () => {
  const { screen, dialog } = await setup()
  const trigger = await openByKeyboard(screen)
  await expect.element(dialog.getByText('gpt-4')).toBeVisible()
  await expect.element(dialog.getByRole('button', { name: 'common.operation.save' })).toBeEnabled()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveStyle({ opacity: '1' })
})

it('plays its exit animation with the content of the model still in place', async () => {
  // The browser setup skips Base UI's wait for animations, and this wait is the contract.
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => void vi.unstubAllGlobals())
  await emulateReducedMotion(false)
  const { screen, dialog } = await setup()
  await openByKeyboard(screen)
  await expect.element(dialog.getByRole('button', { name: 'common.operation.save' })).toBeEnabled()
  const popup = dialog.element()
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const closing = vi.fn<(content: string | null) => void>()
  popup.addEventListener('transitionrun', (event) => {
    if (event.target === popup && popup.hasAttribute('data-ending-style'))
      closing(popup.textContent)
  })
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  expect(closing).toHaveBeenCalledWith(expect.stringContaining('gpt-4'))
})

it('stays open while a save is pending, then reports the save and closes', async () => {
  const { screen, dialog, onChange } = await setup()
  const trigger = await openByKeyboard(screen)
  const save = dialog.getByRole('button', { name: 'common.operation.save' })
  await expect.element(save).toBeEnabled()
  const request = hold(fake.console.workspaces.current.modelProviders.byProvider.models.post)
  await save.click()
  await request.arrived
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog.getByRole('button', { name: /cancel/ })).toBeDisabled()
  await expect.element(dialog).toBeVisible()
  await expect.element(dialog).not.toHaveAttribute('data-ending-style')
  expect(onChange).not.toHaveBeenCalled()
  request.resolve({ result: 'success' })
  await expect.element(dialog).not.toBeInTheDocument()
  expect(onChange).toHaveBeenCalledExactlyOnceWith(provider)
  await expect.element(trigger).toHaveFocus()
})

it('can be dismissed again after a save failed', async () => {
  const { screen, dialog, onChange } = await setup()
  await openByKeyboard(screen)
  const save = dialog.getByRole('button', { name: 'common.operation.save' })
  await expect.element(save).toBeEnabled()
  fake.console.workspaces.current.modelProviders.byProvider.models.post.mockRejectedValueOnce(
    apiError({ status: 400, message: 'Save failed' }),
  )
  await save.click()
  await expect.element(save).toBeEnabled()
  await expect.element(dialog).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  expect(onChange).not.toHaveBeenCalled()
})

it('starts each model from its own saved settings', async () => {
  const { get } = fake.console.workspaces.current.modelProviders.byProvider.models.credentials
  get.mockImplementation(({ query }) => ({
    ...createSettings(query.model),
    load_balancing: {
      enabled: true,
      configs: ['first', 'second'].map((name) => ({
        id: `${query.model}-${name}`,
        credential_id: `${query.model}-${name}`,
        name: `${query.model} ${name}`,
        enabled: query.model === 'gpt-4' || name === 'first',
        credentials: {},
        in_cooldown: false,
        ttl: 0,
      })),
    },
  }))
  const { screen } = await setup()
  const dialog = screen.getByRole('dialog', { name: /configLoadBalancing/ })
  await screen.getByText('gpt-4').hover()
  await configure(screen, 0).click()
  await expect.element(dialog.getByRole('switch', { name: 'gpt-4 second' })).toBeChecked()
  await dialog.getByRole('switch', { name: 'gpt-4 first' }).click()
  await expect.element(dialog.getByRole('switch', { name: 'gpt-4 first' })).not.toBeChecked()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await screen.getByText('gpt-5').hover()
  await configure(screen, 1).click()
  await expect.element(dialog.getByRole('switch', { name: 'gpt-5 first' })).toBeChecked()
  await expect.element(dialog.getByRole('switch', { name: 'gpt-5 second' })).not.toBeChecked()
  await expect.element(dialog.getByRole('switch', { name: /gpt-4/ })).not.toBeInTheDocument()
})

it('keeps the settings of another model open when it replaces a session that is refreshing', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => void vi.unstubAllGlobals())
  await emulateReducedMotion(false)
  const { get, post } = fake.console.workspaces.current.modelProviders.byProvider.models.credentials
  get.mockImplementation(({ query }) =>
    createSettings(query.model, query.model === 'gpt-4' ? [] : undefined),
  )
  const { screen, dialog } = await setup(
    ['gpt-4', 'gpt-5'].map((model) =>
      createModel(model, ConfigurationMethodEnum.customizableModel),
    ),
  )
  await screen.getByText('gpt-4').hover()
  await configure(screen, 0).click()
  await dialog.getByRole('button', { name: /addCredential/ }).click()
  const form = screen.getByRole('dialog', { name: /addModelCredential/ })
  const refresh = createDeferred<ModelCredentialResponse>()
  post.mockImplementationOnce(() => {
    get.mockImplementation(({ query }) =>
      query.model === 'gpt-4' ? refresh.promise : createSettings(query.model),
    )
    return { result: 'success' }
  })
  await form.getByRole('button', { name: 'common.operation.save' }).click()
  await expect.element(form).not.toBeInTheDocument()

  const popup = dialog.element()
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const openNext = vi.fn(() => {
    ;(configure(screen, 1).element() as HTMLElement).click()
  })
  popup.addEventListener('transitionrun', (event) => {
    if (
      event.target === popup &&
      popup.hasAttribute('data-ending-style') &&
      !openNext.mock.calls.length
    )
      openNext()
  })
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog.getByRole('button', { name: 'gpt-5 key' })).toBeVisible()
  expect(openNext).toHaveBeenCalledOnce()
  // Replacing the session cancels its refresh, which then answers with the empty list it had.
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  await expect.element(dialog.getByRole('button', { name: 'gpt-5 key' })).toBeVisible()
  refresh.resolve(createSettings('gpt-4', []))
})

it.each([
  { configFrom: 'predefined-model', fetchFrom: ConfigurationMethodEnum.predefinedModel },
  { configFrom: 'custom-model', fetchFrom: ConfigurationMethodEnum.customizableModel },
])(
  'sends no credential values for a $configFrom after one was edited in the dialog',
  async ({ configFrom, fetchFrom }) => {
    let apiKey = 'old***key'
    const secretField = (variable: string, label: string, required: boolean) => ({
      variable,
      type: 'secret-input' as const,
      label: { en_US: label },
      required,
      max_length: 0,
      show_on: [],
    })
    const form = [
      secretField('api_key', 'API key', true),
      secretField('organization', 'Organization', false),
    ]
    const edit = vi.fn(() => {
      apiKey = 'new***key'
      return { result: 'success' }
    })
    const entry = { enabled: true, in_cooldown: false, ttl: 0 }
    const inherited = { ...entry, id: 'cfg-inherit', credential_id: null, name: '__inherit__' }
    const primary = { ...entry, id: 'cfg-1', credential_id: 'Primary key', name: 'Primary key' }
    fake.use({
      console: {
        workspaces: {
          current: {
            modelProviders: {
              get: () => ({
                data: [
                  createProviderResponseFixture({
                    provider,
                    provider_credential_schema: { credential_form_schemas: form },
                    model_credential_schema: {
                      model: { label: { en_US: 'Model' } },
                      credential_form_schemas: form,
                    },
                  }),
                ],
              }),
              byProvider: {
                credentials: { get: () => ({ credentials: { api_key: apiKey } }), put: edit },
                models: {
                  credentials: {
                    get: () => ({
                      ...createSettings('gpt-4', ['Primary key']),
                      credentials: { api_key: apiKey },
                      load_balancing: {
                        enabled: true,
                        configs: [
                          { ...inherited, credentials: {} },
                          { ...primary, credentials: { api_key: apiKey } },
                        ],
                      },
                    }),
                    put: edit,
                  },
                },
              },
            },
          },
        },
      },
    })
    const { screen } = await setup([createModel('gpt-4', fetchFrom)])
    const dialog = screen.getByRole('dialog', { name: /configLoadBalancing/ })
    await screen.getByText('gpt-4').hover()
    await configure(screen, 0).click()
    await dialog.getByRole('button', { name: /addCredential/ }).click()
    await screen.getByRole('button', { name: 'common.operation.edit' }).click()
    const editor = screen.getByRole('dialog', { name: /editModelCredential/ })
    await editor.getByLabelText(/API key/).fill('new-key')
    await editor.getByRole('button', { name: 'common.operation.save' }).click()
    await expect.element(editor).not.toBeInTheDocument()
    expect(edit).toHaveBeenCalledOnce()
    expect(apiKey).toBe('new***key')

    const save = dialog.getByRole('button', { name: 'common.operation.save' })
    await expect.element(save).toBeEnabled()
    await save.click()
    await expect.element(dialog).not.toBeInTheDocument()
    const { post } = fake.console.workspaces.current.modelProviders.byProvider.models
    expect(post).toHaveBeenCalledExactlyOnceWith({
      params: { provider },
      body: {
        config_from: configFrom,
        credential_id: 'Primary key',
        model: 'gpt-4',
        model_type: 'llm',
        load_balancing: {
          enabled: true,
          configs: [{ ...inherited, credential_id: undefined }, primary],
        },
      },
    })
  },
)
