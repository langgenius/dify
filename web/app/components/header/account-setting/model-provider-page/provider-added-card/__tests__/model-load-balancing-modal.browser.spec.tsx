import { zModelCredentialResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createProviderResponseFixture } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { ConfigurationMethodEnum, ModelStatusEnum, ModelTypeEnum } from '../../declarations'
import { modelProviderDetailsQueryOptions } from '../../utils'
import ModelLoadBalancingModal from '../model-load-balancing-modal'

const provider = modelProviderDetailsQueryOptions().select({
  data: [createProviderResponseFixture({ provider: 'test-provider' })],
}).data[0]!
const model = {
  model: 'gpt-4',
  label: { en_US: 'GPT-4', zh_Hans: 'GPT-4' },
  model_type: ModelTypeEnum.textGeneration,
  fetch_from: ConfigurationMethodEnum.predefinedModel,
  status: ModelStatusEnum.active,
  model_properties: {},
  load_balancing_enabled: false,
}

function ModelSettings() {
  const [open, setOpen] = useState(true)
  return (
    <ModelLoadBalancingModal
      provider={provider}
      model={model}
      configurateMethod={ConfigurationMethodEnum.predefinedModel}
      open={open}
      onClose={() => setOpen(false)}
    />
  )
}

// spec: credential-management/save-dismisses-read-only-model-settings-on-a-restricted-cloud-plan
it('closes read-only Cloud model settings from Save without writing model settings', async () => {
  onTestFinished(
    installFakeApi({
      console: {
        workspaces: {
          current: {
            modelProviders: {
              byProvider: {
                models: {
                  credentials: {
                    get: async () =>
                      zModelCredentialResponse.parse({
                        credentials: {},
                        load_balancing: { configs: [], enabled: false, effective_enabled: false },
                        available_credentials: [],
                      }),
                  },
                },
              },
            },
          },
        },
      },
    }),
  )
  const { wrapper } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
    features: { model_load_balancing_enabled: false },
    currentWorkspace: { role: 'owner' },
  })

  await render(
    <NuqsTestingAdapter>
      <ModelSettings />
    </NuqsTestingAdapter>,
    { wrapper },
  )

  const dialog = page.getByRole('dialog')
  await expect.element(dialog.getByRole('note')).toBeVisible()
  await dialog.getByRole('button', { name: 'common.operation.save' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
})
