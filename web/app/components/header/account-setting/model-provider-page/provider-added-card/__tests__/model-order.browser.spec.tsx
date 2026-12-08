import type { ModelItem } from '../../declarations'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createProviderSummaryFixture } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { ConfigurationMethodEnum, ModelStatusEnum, ModelTypeEnum } from '../../declarations'
import ModelList from '../model-list'

const PROVIDER = 'langgenius/openai_api_compatible/openai_api_compatible'

const provider = createProviderSummaryFixture({
  provider: PROVIDER,
  configurate_methods: ['customizable-model'],
  custom_configuration: { has_custom_models: true },
})

const model = (name: string, fetchFrom: ModelItem['fetch_from']): ModelItem => ({
  model: name,
  label: { en_US: name, zh_Hans: name },
  model_type: ModelTypeEnum.textGeneration,
  fetch_from: fetchFrom,
  status: ModelStatusEnum.active,
  model_properties: {},
  load_balancing_enabled: false,
})

const models = [
  model('alpha', ConfigurationMethodEnum.customizableModel),
  model('beta', ConfigurationMethodEnum.customizableModel),
  model('gamma', ConfigurationMethodEnum.customizableModel),
]

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        modelProviders: {
          byProvider: { models: { order: { patch: () => ({ result: 'success' }) } } },
        },
      },
    },
  },
})

async function renderModelList() {
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['plugin.model_config'],
    systemFeatures: { deployment_edition: 'COMMUNITY' },
    features: {},
  })
  return render(
    <NuqsTestingAdapter>
      <Wrapper>
        <ModelList provider={provider} models={models} onCollapse={() => {}} />
      </Wrapper>
    </NuqsTestingAdapter>,
  )
}

async function moveToTop(screen: Awaited<ReturnType<typeof renderModelList>>, name: string) {
  const handle = screen.getByRole('button', { name: new RegExp(`sort\\.handle.*"${name}"`) })
  await expect.element(handle).toBeEnabled()
  handle.element().focus()
  await userEvent.keyboard('{Enter}')
  await expect.element(handle).toHaveAttribute('aria-pressed', 'true')
  await userEvent.keyboard('{ArrowUp}')
  await userEvent.keyboard('{ArrowUp}')
  await userEvent.keyboard('{Enter}')
}

it('saves the reordered custom models and closes the editor', async () => {
  const screen = await renderModelList()

  await screen.getByRole('button', { name: /modelOrder\.sort/ }).click()
  const dialog = screen.getByRole('dialog', { name: /modelOrder\.title/ })
  await expect.element(dialog).toBeVisible()
  await expect.element(dialog.getByRole('button', { name: /operation\.save/ })).toBeDisabled()

  await moveToTop(screen, 'gamma')
  await dialog.getByRole('button', { name: /operation\.save/ }).click()

  await expect.element(dialog).not.toBeInTheDocument()
  expect(
    fake.console.workspaces.current.modelProviders.byProvider.models.order.patch,
  ).toHaveBeenCalledWith({
    params: { provider: PROVIDER },
    body: { model_type: 'llm', models: ['gamma', 'alpha', 'beta'] },
  })
})

it('keeps the editor open with the draft when the order is rejected', async () => {
  fake.use({
    console: {
      workspaces: {
        current: {
          modelProviders: {
            byProvider: {
              models: {
                order: {
                  patch: () => {
                    throw apiError({
                      status: 409,
                      message: 'Reload and try again.',
                      code: 'custom_model_order_conflict',
                    })
                  },
                },
              },
            },
          },
        },
      },
    },
  })
  const screen = await renderModelList()

  await screen.getByRole('button', { name: /modelOrder\.sort/ }).click()
  const dialog = screen.getByRole('dialog', { name: /modelOrder\.title/ })
  await moveToTop(screen, 'beta')
  await dialog.getByRole('button', { name: /operation\.save/ }).click()

  await expect
    .poll(
      () =>
        fake.console.workspaces.current.modelProviders.byProvider.models.order.patch.mock.calls
          .length,
    )
    .toBe(1)
  await expect.element(dialog).toBeVisible()
  await expect.element(dialog.getByRole('button', { name: /operation\.save/ })).toBeEnabled()
})
