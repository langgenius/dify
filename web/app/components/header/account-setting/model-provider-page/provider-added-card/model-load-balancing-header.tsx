import type { ModelProviderSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ModelItem, ModelProvider } from '../declarations'
import { DialogBody, DialogHeader, DialogTitle } from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import ModelIcon from '../model-icon'
import ModelName from '../model-name'

type ModelLoadBalancingHeaderProps = {
  provider: ModelProvider | ModelProviderSummaryResponse
  model: ModelItem
  /** Whether the draft balances requests over several credentials. */
  isBalancing?: boolean
}

export function ModelLoadBalancingHeader({
  provider,
  model,
  isBalancing,
}: ModelLoadBalancingHeaderProps) {
  const { t } = useTranslation(['modelProvider'])

  return (
    <DialogHeader>
      <DialogTitle>
        {isBalancing
          ? t(($) => $['modelProvider.auth.configLoadBalancing'], { ns: 'modelProvider' })
          : t(($) => $['modelProvider.auth.configModel'], { ns: 'modelProvider' })}
      </DialogTitle>
      <div className="flex h-5 items-center">
        <ModelIcon className="me-2 shrink-0" provider={provider} modelName={model.model} />
        <ModelName
          className="grow system-md-regular text-text-secondary"
          modelItem={model}
          showModelType
          showMode
          showContextSize
        />
      </div>
    </DialogHeader>
  )
}

/** Stands in for the settings while their code, the provider or the credentials load. */
export function ModelLoadBalancingLoading(
  props: Pick<ModelLoadBalancingHeaderProps, 'provider' | 'model'>,
) {
  return (
    <>
      <ModelLoadBalancingHeader {...props} />
      <DialogBody>
        <LoadingPlaceholder />
      </DialogBody>
    </>
  )
}
