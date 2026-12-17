import type { BuilderModelError } from '../../session/errors'
import type { SessionModel, SessionView } from '../../types'
import { createStore, Provider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createDifyBuilderRuntime } from '@/test/fixtures/dify-builder'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { builderModel, createBuilderQueryClient } from '../../__tests__/model-fixtures'
import { DifyBuilderPanelFooter } from '../../panel/footer'
import {
  difyBuilderSessionBusyAtom,
  difyBuilderSessionLastErrorAtom,
  difyBuilderSessionViewAtom,
} from '../../session/state'
import { difyBuilderDraftAtom, difyBuilderRuntimeAtom } from '../../state'

const initialModel: SessionModel = { ...builderModel, completion_params: { temperature: 0.4 } }

async function renderComposer({
  error,
  draft = '',
  decision,
  workspacePermissionKeys = [],
}: {
  error?: BuilderModelError
  draft?: string
  decision?: SessionView['decision']
  workspacePermissionKeys?: string[]
} = {}) {
  onTestFinished(guardUnexpectedFetch())
  const queryClient = createBuilderQueryClient()
  onTestFinished(() => queryClient.clear())
  for (const model of ['gpt-4.1', 'gpt-4o'])
    queryClient.setQueryData(
      consoleQuery.workspaces.current.modelProviders.byProvider.models.parameterRules.get.queryKey({
        input: { params: { provider: 'openai' }, query: { model } },
      }),
      {
        data: [
          {
            name: 'temperature',
            type: 'float',
            label: { en_US: 'Temperature' },
            default: 0.4,
            min: 0,
            max: 1,
            required: true,
            options: [],
          },
        ],
      },
    )
  const { wrapper: Wrapper } = createConsoleQueryWrapper({ queryClient, workspacePermissionKeys })
  const store = createStore()
  const view: SessionView = {
    session_id: 'session-1',
    version: 1,
    phase: decision ? 'plan' : 'understand',
    run_status: decision ? 'waiting_confirmation' : 'waiting_input',
    decision,
    canvas_read_only: false,
    interrupted: false,
    reply_language: '',
    conversation_last_seq: -1,
    model: initialModel,
  }
  const updateModel = vi.fn<(model: SessionModel) => Promise<boolean>>().mockResolvedValue(true)
  const sendMessage = vi.fn(async () => true)
  store.set(queryClientAtom, queryClient)
  store.set(difyBuilderSessionViewAtom, view)
  store.set(difyBuilderDraftAtom, draft)
  if (error) store.set(difyBuilderSessionLastErrorAtom, error)
  store.set(
    difyBuilderRuntimeAtom,
    createDifyBuilderRuntime({
      session: {
        async updateModel(model) {
          store.set(difyBuilderSessionBusyAtom, true)
          try {
            return await updateModel(model)
          } finally {
            store.set(difyBuilderSessionBusyAtom, false)
          }
        },
        sendMessage,
      },
    }),
  )
  const screen = await render(
    <Wrapper>
      <NuqsTestingAdapter>
        <Provider store={store}>
          <div className="isolate">
            <DifyBuilderPanelFooter focusTargetRef={{ current: null }} />
          </div>
        </Provider>
      </NuqsTestingAdapter>
    </Wrapper>,
  )
  return { screen, updateModel, sendMessage }
}

it('retries only the failed prompt and never resends it automatically', async () => {
  const draft = 'Build a support workflow'
  const { screen, sendMessage } = await renderComposer({
    draft,
    error: { code: 'builder_model_invocation_failed', retryPrompt: draft },
    workspacePermissionKeys: ['plugin.model_config'],
  })
  const prompt = screen.getByRole('textbox')
  const retry = screen.getByRole('button', { name: 'common.operation.retry' })
  await expect
    .element(prompt)
    .toHaveAccessibleDescription('requestErrors.code.builder_model_invocation_failed')
  await expect
    .element(screen.getByRole('button', { name: 'difyBuilder.configureModel' }))
    .not.toBeInTheDocument()
  await expect.element(retry).toBeVisible()
  expect(retry.element().getBoundingClientRect().bottom).toBeLessThanOrEqual(
    prompt.element().getBoundingClientRect().top,
  )
  await prompt.fill('A different request')
  await expect.element(retry).not.toBeInTheDocument()
  await prompt.fill(draft)
  expect(sendMessage).not.toHaveBeenCalled()
  await retry.click()
  expect(sendMessage).toHaveBeenCalledExactlyOnceWith(draft)
})

it('lets users switch a disallowed model without resending or losing their draft', async () => {
  const draft = 'Build a support workflow'
  const { screen, sendMessage, updateModel } = await renderComposer({
    draft,
    error: { code: 'builder_model_not_allowed' },
    workspacePermissionKeys: ['plugin.model_config'],
  })
  const alert = screen.getByRole('alert')
  await expect.element(alert).toHaveTextContent('requestErrors.code.builder_model_not_allowed')
  await expect
    .element(screen.getByRole('button', { name: 'common.operation.retry' }))
    .not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'difyBuilder.configureModel' }))
    .not.toBeInTheDocument()
  await screen.getByRole('button', { name: /difyBuilder.switchModel/ }).click()
  const settings = screen.getByRole('dialog', { name: 'modelProvider.modelProvider.modelSettings' })
  await settings.getByRole('button', { name: /^gpt-4\.1/ }).click()
  await screen.getByRole('button', { name: /^gpt-4o/ }).click()
  await settings.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(alert).not.toBeInTheDocument()
  expect(updateModel).toHaveBeenCalledExactlyOnceWith({ ...builderModel, name: 'gpt-4o' })
  await expect.element(screen.getByRole('textbox')).toHaveValue(draft)
  expect(sendMessage).not.toHaveBeenCalled()
})

it('keeps the model error and recovery actions above plan approval', async () => {
  const { screen } = await renderComposer({
    error: { code: 'builder_model_unavailable' },
    decision: {
      title: 'Apply this workflow plan?',
      default_option_id: 'approve_plan',
      options: [{ id: 'approve_plan', label: 'Approve plan', is_default: true }],
      submit: { id: 'confirm', label: 'Submit', kind: 'primary' },
    },
    workspacePermissionKeys: ['plugin.model_config'],
  })
  const approval = screen.getByRole('region', { name: 'Apply this workflow plan?' })
  const alert = screen.getByRole('alert')
  await expect.element(alert).toHaveTextContent('requestErrors.code.builder_model_unavailable')
  await expect.element(approval).toBeVisible()
  for (const action of [
    screen.getByRole('button', { name: 'difyBuilder.configureModel' }),
    screen.getByRole('button', { name: /difyBuilder.switchModel/ }),
  ]) {
    await expect.element(action).toBeVisible()
    const { top, bottom } = action.element().getBoundingClientRect()
    expect(top).toBeGreaterThanOrEqual(alert.element().getBoundingClientRect().bottom)
    expect(bottom).toBeLessThanOrEqual(approval.element().getBoundingClientRect().top)
  }
  await expect
    .element(screen.getByRole('button', { name: 'common.operation.retry' }))
    .not.toBeInTheDocument()
})

it('does not offer provider settings to a member without model configuration permission', async () => {
  const { screen } = await renderComposer({ error: { code: 'builder_model_unavailable' } })
  await expect
    .element(screen.getByRole('alert'))
    .toHaveTextContent('requestErrors.code.builder_model_unavailable')
  await expect
    .element(screen.getByRole('button', { name: 'difyBuilder.configureModel' }))
    .not.toBeInTheDocument()
})

it('applies the final decimal on close and keeps it available after a failed update', async () => {
  const { screen, updateModel } = await renderComposer()
  const firstSave = createDeferred<boolean>()
  updateModel.mockReturnValueOnce(firstSave.promise)
  const prompt = screen.getByRole('textbox', { name: 'difyBuilder.messagePlaceholder' })
  await prompt.fill('Unsent prompt')
  const trigger = screen.getByRole('button', { name: initialModel.name })
  await trigger.click()
  const settings = screen.getByRole('dialog', { name: 'modelProvider.modelProvider.modelSettings' })
  const temperature = settings.getByRole('spinbutton', { name: 'Temperature' })
  await temperature.fill('')
  await userEvent.keyboard('0.75')
  await expect.element(temperature).toHaveValue(0.75)
  expect(updateModel).not.toHaveBeenCalled()

  await settings.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(settings).not.toBeInTheDocument()
  await expect.element(prompt).toBeDisabled()
  await expect.element(trigger).toHaveFocus()
  const expectedModel = { ...initialModel, completion_params: { temperature: 0.75 } }
  expect(updateModel).toHaveBeenCalledExactlyOnceWith(expectedModel)

  firstSave.resolve(false)
  await expect.element(prompt).toBeEnabled()
  await trigger.click()
  await expect.element(temperature).toHaveValue(0.75)
  await userEvent.keyboard('{Escape}')
  await expect.element(settings).not.toBeInTheDocument()
  await expect.element(prompt).toHaveValue('Unsent prompt')
  expect(updateModel).toHaveBeenCalledTimes(2)
  expect(updateModel).toHaveBeenLastCalledWith(expectedModel)
})

it('closes unchanged settings without applying a model', async () => {
  const { screen, updateModel } = await renderComposer()
  const trigger = screen.getByRole('button', { name: initialModel.name })
  const settings = screen.getByRole('dialog', { name: 'modelProvider.modelProvider.modelSettings' })
  const close = settings.getByRole('button', { name: 'common.operation.close' })
  await trigger.click()
  await close.click()
  await expect.element(settings).not.toBeInTheDocument()

  await trigger.click()
  const temperature = settings.getByRole('spinbutton', { name: 'Temperature' })
  await temperature.fill('0.8')
  await temperature.fill('0.4')
  await screen.getByRole('textbox', { name: 'difyBuilder.messagePlaceholder' }).click()
  await expect.element(settings).not.toBeInTheDocument()
  expect(updateModel).not.toHaveBeenCalled()
})

it('applies a new model before allowing a message to be sent', async () => {
  const { screen, updateModel, sendMessage } = await renderComposer()
  const save = createDeferred<boolean>()
  updateModel.mockReturnValueOnce(save.promise)
  const prompt = screen.getByRole('textbox', { name: 'difyBuilder.messagePlaceholder' })
  await prompt.fill('Next prompt')
  const trigger = screen.getByRole('button', { name: initialModel.name })
  await trigger.click()
  const settings = screen.getByRole('dialog', { name: 'modelProvider.modelProvider.modelSettings' })
  await settings.getByRole('button', { name: /^gpt-4\.1/ }).click()
  await screen.getByRole('button', { name: /^gpt-4o/ }).click()
  await expect.element(settings.getByRole('button', { name: /^gpt-4o/ })).toBeVisible()

  const send = screen.getByRole('button', { name: 'difyBuilder.messageSend' })
  await send.click()
  await expect.element(settings).not.toBeInTheDocument()
  await expect.element(send).toBeDisabled()
  expect(updateModel).toHaveBeenCalledExactlyOnceWith({
    ...initialModel,
    name: 'gpt-4o',
    completion_params: {},
  })
  expect(sendMessage).not.toHaveBeenCalled()

  save.resolve(true)
  await expect.element(send).toBeEnabled()
  await send.click()
  expect(sendMessage).toHaveBeenCalledExactlyOnceWith('Next prompt')
})
