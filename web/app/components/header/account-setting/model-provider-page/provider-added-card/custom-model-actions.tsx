import type { ModelProviderSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ModelProvider } from '../declarations'
import AddCustomModel from '../model-auth/add-custom-model'
import ManageCustomModelCredentials from '../model-auth/manage-custom-model-credentials'

type CustomModelActionsProps = {
  provider: ModelProviderSummaryResponse | ModelProvider
}

export function CustomModelActions({ provider }: CustomModelActionsProps) {
  const hasCustomModels =
    'has_custom_models' in provider.custom_configuration
      ? provider.custom_configuration.has_custom_models
      : !!provider.custom_configuration.custom_models?.length

  return (
    <>
      {hasCustomModels && <ManageCustomModelCredentials providerName={provider.provider} />}
      <AddCustomModel providerName={provider.provider} />
    </>
  )
}
