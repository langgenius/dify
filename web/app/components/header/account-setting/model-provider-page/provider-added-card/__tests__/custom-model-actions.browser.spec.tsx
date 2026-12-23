import type { ProviderResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  createProviderResponseFixture,
  createProviderSummaryFixture,
  seedModelProviderQueries,
} from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { ModelCredentialDialog } from '../../model-modal/dialog'
import LazyCustomModelActions from '../lazy-custom-model-actions'

const provider = 'langgenius/openai/openai'
const configurate_methods: ProviderResponse['configurate_methods'] = ['customizable-model']
const credential = { credential_id: 'credential-1', credential_name: 'Production key' }

const fake = setupFakeApi({
  console: { workspaces: { current: { modelProviders: { get: () => ({ data: [] }) } } } },
})

async function setup(addableModels: string[] = []) {
  fake.console.workspaces.current.modelProviders.get.mockImplementation(() => ({
    data: [
      createProviderResponseFixture({
        provider,
        configurate_methods,
        custom_configuration: {
          status: 'active',
          custom_models: [
            {
              model: 'custom-gpt',
              model_type: 'llm',
              credentials: null,
              unadded_to_model_list: false,
              current_credential_id: credential.credential_id,
              current_credential_name: credential.credential_name,
              available_model_credentials: [credential],
            },
          ],
          can_added_models: addableModels.map((model) => ({ model, model_type: 'llm' })),
        },
      }),
    ],
  }))
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['credential.use', 'credential.create', 'credential.manage'],
  })
  seedModelProviderQueries(queryClient)
  return render(
    <Wrapper>
      <LazyCustomModelActions
        provider={createProviderSummaryFixture({
          provider,
          configurate_methods,
          custom_configuration: { status: 'active', has_custom_models: true },
        })}
      />
      <ModelCredentialDialog />
    </Wrapper>,
  )
}

it.each([
  { action: 'the new-model form', button: /modelProvider.addModel/, addableModels: [] },
  { action: 'the addable models', button: /modelProvider.addModel/, addableModels: ['gpt-5'] },
  { action: 'the saved credentials', button: /manageCredentials/, addableModels: [] },
])(
  'returns focus to its button after the first press loads and opens $action',
  async ({ button, addableModels }) => {
    const screen = await setup(addableModels)
    const trigger = screen.getByRole('button', { name: button })
    await trigger.click()
    await expect.element(screen.getByRole('dialog')).toBeVisible()
    await userEvent.keyboard('{Escape}')
    await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
  },
)
