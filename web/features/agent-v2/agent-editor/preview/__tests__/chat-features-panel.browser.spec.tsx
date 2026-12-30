import type { AgentSoulAppFeaturesConfig } from '@dify/contracts/api/console/agent/types.gen'
import type { ReactNode } from 'react'
import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { createInstance } from 'i18next'
import { useAtomValue, useSetAtom } from 'jotai'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { useState } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  agentSoulConfigToFormState,
  formStateToAgentSoulConfig,
} from '@/features/agent-v2/agent-composer/conversions'
import { defaultAgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { AgentComposerProvider } from '@/features/agent-v2/agent-composer/provider'
import { agentComposerDraftAtom } from '@/features/agent-v2/agent-composer/store'
import { agentComposerModelAtom } from '@/features/agent-v2/agent-composer/store-modules/model'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import appDebug from '@/i18n/locales/en-US/app-debug.json'
import common from '@/i18n/locales/en-US/common.json'
import fileUpload from '@/i18n/locales/en-US/file-upload.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { consoleQuery } from '@/service/console'
import {
  createCatalogModelFixture,
  createDefaultModelFixture,
  createModelCatalogFixture,
  seedModelProviderQueries,
} from '@/test/console/model-provider'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { AgentChatFeaturesPanel } from '../chat-features-panel'

vi.unmock('react-i18next')

const textModel = { provider: 'openai', model: 'text-model' }
const visionModel = { provider: 'openai', model: 'vision-model' }
const imageFeatures: AgentSoulAppFeaturesConfig = {
  file_upload: {
    enabled: true,
    allowed_file_types: ['image', 'document'],
    allowed_file_extensions: ['.png', '.pdf'],
    allowed_file_upload_methods: ['local_file', 'remote_url'],
    number_limits: 5,
    image: { enabled: true, detail: 'high', number_limits: 2 },
  },
}
const initialDraft: AgentSoulConfigFormState = {
  ...defaultAgentSoulConfigFormState,
  model: textModel,
  appFeatures: imageFeatures,
}

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        models: {
          modelTypes: {
            byModelType: {
              get: () => ({
                data: [
                  createModelCatalogFixture({
                    models: [
                      createCatalogModelFixture({ model: textModel.model, features: [] }),
                      createCatalogModelFixture({ model: visionModel.model, features: ['vision'] }),
                    ],
                  }),
                ],
              }),
            },
          },
        },
        defaultModel: {
          get: () => ({ data: createDefaultModelFixture({ model: visionModel.model }) }),
        },
      },
    },
  },
})

function PanelOwner({
  snapshot,
  disabled = false,
}: {
  snapshot?: AgentSoulAppFeaturesConfig
  disabled?: boolean
}) {
  const draft = useAtomValue(agentComposerDraftAtom)
  const setModel = useSetAtom(agentComposerModelAtom)
  const [show, setShow] = useState(true)
  return (
    <>
      <button onClick={() => setShow(true)} type="button">
        Open features
      </button>
      <button onClick={() => setModel(visionModel)} type="button">
        Use vision model
      </button>
      <AgentChatFeaturesPanel
        model={draft.model}
        appFeatures={snapshot}
        disabled={disabled}
        show={show}
        onClose={() => setShow(false)}
      />
      <output aria-label="Saved configuration">
        {JSON.stringify(
          formStateToAgentSoulConfig({ formState: draft, currentModel: draft.model }),
        )}
      </output>
    </>
  )
}

async function renderPanel(
  draft = initialDraft,
  snapshot?: AgentSoulAppFeaturesConfig,
  disabled = false,
) {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    fallbackLng: 'en-US',
    keySeparator: false,
    interpolation: { escapeValue: false },
    resources: { 'en-US': { common, appDebug, fileUpload, agentV2, workflow } },
  })
  const queryClient = createConsoleQueryClient()
  seedModelProviderQueries(queryClient)
  queryClient.removeQueries({
    queryKey: consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryKey({
      input: { params: { model_type: 'llm' } },
    }),
  })
  queryClient.removeQueries({
    queryKey: consoleQuery.workspaces.current.defaultModel.get.queryKey({
      input: { query: { model_type: 'llm' } },
    }),
  })
  const { wrapper: ConsoleWrapper } = createConsoleQueryWrapper({ queryClient })
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <ConsoleWrapper>
      <I18nextProvider i18n={i18n}>
        <NuqsTestingAdapter>{children}</NuqsTestingAdapter>
      </I18nextProvider>
    </ConsoleWrapper>
  )
  return render(
    <AgentComposerProvider initialDraft={draft}>
      <PanelOwner snapshot={snapshot} disabled={disabled} />
    </AgentComposerProvider>,
    { wrapper: Wrapper },
  )
}

it('updates the image capability warning when the configured model changes', async () => {
  await renderPanel()
  await expect.element(page.getByText('Only supports vision models')).toBeVisible()
  await expect
    .element(page.getByRole('radio', { name: 'Low', exact: true }))
    .not.toBeInTheDocument()
  await page.getByRole('button', { name: 'Close', exact: true }).click()
  await page.getByRole('button', { name: 'Use vision model' }).click()
  await page.getByRole('button', { name: 'Open features' }).click()
  await expect.element(page.getByText('Only supports vision models')).not.toBeInTheDocument()
  await expect.element(page.getByRole('radio', { name: 'High', exact: true })).toBeChecked()
})

it('persists image resolution through reopening and a new editor session while retaining attachments', async () => {
  const view = await renderPanel({ ...initialDraft, model: visionModel })
  await page.getByRole('radio', { name: 'Low', exact: true }).click()
  await page.getByRole('button', { name: 'Close', exact: true }).click()
  const saved = page.getByRole('status', { name: 'Saved configuration' })
  await expect.element(saved).toMatchTextContent('"detail":"low"')
  await page.getByRole('button', { name: 'Open features' }).click()
  await expect.element(page.getByRole('radio', { name: 'Low', exact: true })).toBeChecked()
  await page.getByRole('button', { name: 'Close', exact: true }).click()

  const configuration = formStateToAgentSoulConfig({ formState: initialDraft })
  Object.assign(configuration, JSON.parse(saved.element().textContent))
  expect(configuration.app_features?.file_upload).toEqual({
    ...imageFeatures.file_upload,
    image: { enabled: true, detail: 'low', number_limits: 2 },
  })
  await view.unmount()
  await renderPanel(agentSoulConfigToFormState(configuration))
  await expect.element(page.getByRole('radio', { name: 'Low', exact: true })).toBeChecked()
})

it('does not classify missing model metadata as incompatible', async () => {
  await renderPanel({ ...initialDraft, model: { provider: 'openai', model: 'unavailable-model' } })
  await expect
    .poll(() => fake.console.workspaces.current.models.modelTypes.byModelType.get.mock.calls.length)
    .toBe(1)
  await expect.element(page.getByText('Only supports vision models')).not.toBeInTheDocument()
  await expect.element(page.getByRole('radiogroup', { name: 'Resolution' })).not.toBeInTheDocument()
})

it('keeps document-only uploads independent of vision capabilities', async () => {
  await renderPanel({
    ...initialDraft,
    appFeatures: { file_upload: { enabled: true, allowed_file_types: ['document'] } },
  })
  await expect.element(page.getByRole('switch', { name: 'File Upload' })).toBeChecked()
  await expect.element(page.getByText('Only supports vision models')).not.toBeInTheDocument()
  expect(fake.console.workspaces.current.models.modelTypes.byModelType.get).not.toHaveBeenCalled()
})

it('uses the workspace default model when the Agent has no explicit model', async () => {
  await renderPanel({ ...initialDraft, model: undefined })
  await expect.element(page.getByRole('radio', { name: 'High', exact: true })).toBeChecked()
})

it('shows a read-only snapshot resolution without modifying the editable draft', async () => {
  await renderPanel(
    {
      ...initialDraft,
      model: visionModel,
      appFeatures: { file_upload: { enabled: true, image: { detail: 'low' } } },
    },
    imageFeatures,
    true,
  )
  await expect.element(page.getByRole('radio', { name: 'High', exact: true })).toBeChecked()
  await expect.element(page.getByRole('radio', { name: 'Low', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: 'Close', exact: true }).click()
  await expect
    .element(page.getByRole('status', { name: 'Saved configuration' }))
    .toMatchTextContent('"detail":"low"')
})

it('matches the preview default when image resolution has not been saved', async () => {
  await renderPanel({
    ...initialDraft,
    model: visionModel,
    appFeatures: { file_upload: { enabled: true } },
  })
  await expect.element(page.getByRole('radio', { name: 'Low', exact: true })).toBeChecked()
  await page.getByRole('radio', { name: 'High', exact: true }).click()
  await page.getByRole('button', { name: 'Close', exact: true }).click()
  await expect
    .element(page.getByRole('status', { name: 'Saved configuration' }))
    .toMatchTextContent('"detail":"high"')
})
