import { zModelCredentialResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  createProviderResponseFixture,
  createProviderSummaryFixture,
} from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { ConfigurationMethodEnum, ModelStatusEnum, ModelTypeEnum } from '../../declarations'
import ModelLoadBalancingSession from '../model-load-balancing-session'

const provider = createProviderResponseFixture({ provider: 'test-provider' })
const model = {
  model: 'gpt-4',
  label: { en_US: 'GPT-4', zh_Hans: 'GPT-4' },
  model_type: ModelTypeEnum.textGeneration,
  fetch_from: ConfigurationMethodEnum.predefinedModel,
  status: ModelStatusEnum.active,
  model_properties: {},
  load_balancing_enabled: false,
}

// spec: credential-management/save-dismisses-read-only-model-settings-on-a-restricted-cloud-plan
it('shows saved Cloud load balancing as read-only and closes from Save without writing', async () => {
  onTestFinished(
    installFakeApi({
      console: {
        workspaces: {
          current: {
            modelProviders: {
              get: async () => ({ data: [provider] }),
              byProvider: {
                models: {
                  credentials: {
                    get: async () =>
                      zModelCredentialResponse.parse({
                        credentials: {},
                        load_balancing: {
                          configs: [
                            {
                              id: 'config-1',
                              credential_id: 'credential-1',
                              name: 'Saved credential',
                              credentials: {},
                              enabled: true,
                              in_cooldown: false,
                              ttl: 0,
                            },
                          ],
                          enabled: true,
                          effective_enabled: false,
                        },
                        available_credentials: [
                          { credential_id: 'credential-1', credential_name: 'Saved credential' },
                        ],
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
    workspacePermissionKeys: ['credential.use'],
  })

  const onSaved = vi.fn()
  await render(
    <NuqsTestingAdapter>
      <Dialog defaultOpen>
        <DialogContent>
          <ModelLoadBalancingSession
            provider={createProviderSummaryFixture({ provider: provider.provider })}
            model={model}
            onSaved={onSaved}
            onClose={() => {}}
          />
        </DialogContent>
      </Dialog>
    </NuqsTestingAdapter>,
    { wrapper },
  )

  const dialog = page.getByRole('dialog')
  await expect.element(dialog.getByRole('note')).toBeVisible()
  await expect
    .element(dialog.getByText('modelProvider.modelProvider.auth.addCredential', { exact: true }))
    .not.toBeInTheDocument()
  const savedSwitch = dialog.getByRole('switch', { name: 'Saved credential', includeHidden: true })
  await expect.element(savedSwitch).toBeVisible()
  await expect.element(savedSwitch).toHaveAttribute('aria-disabled', 'true')
  await expect.element(savedSwitch).toBeChecked()
  await dialog.getByRole('button', { name: 'common.operation.save' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(onSaved).not.toHaveBeenCalled()
})
