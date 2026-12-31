import type { ModelProviderSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
import type { ModelItem, ModelProvider } from '../declarations'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { Suspense, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { canConfigureModelsAtom } from '../atoms'
import { ConfigurationMethodEnum, ModelStatusEnum } from '../declarations'
import { CustomModelActions } from './custom-model-actions'
import { ModelLoadBalancingSession } from './lazy-model-load-balancing-session'
import ModelListItem from './model-list-item'
import { ModelLoadBalancingLoading } from './model-load-balancing-header'

type ModelListProps = {
  provider: ModelProvider | ModelProviderSummaryResponse
  models: ModelItem[]
  onCollapse: () => void
  onChange?: (provider: string) => void
}

const getModelKey = (model: ModelItem) => `${model.model}-${model.model_type}-${model.fetch_from}`

const saveFilter = {
  mutationKey: consoleQuery.workspaces.current.modelProviders.byProvider.models.post.mutationKey(),
  exact: true,
}

export default function ModelList({ provider, models, onCollapse, onChange }: ModelListProps) {
  const { t } = useTranslation(['common', 'modelProvider'])
  const queryClient = useQueryClient()
  const dialogActionsRef = useRef<DialogActions>(null)
  const canConfigureModels = useAtomValue(canConfigureModelsAtom)
  const isConfigurable = provider.configurate_methods.some(
    (method) => method === ConfigurationMethodEnum.customizableModel,
  )
  const { mutateAsync: enableModel, isPending: isEnablingAll } = useMutation(
    consoleQuery.workspaces.current.modelProviders.byProvider.models.enable.patch.mutationOptions(),
  )

  const disabledModels = models.filter(
    (model) => model.status === ModelStatusEnum.disabled && !model.deprecated,
  )
  const enableAllModels = async () => {
    const results = await Promise.allSettled(
      disabledModels.map((model) =>
        enableModel({
          params: { provider: provider.provider },
          body: { model: model.model, model_type: model.model_type },
        }),
      ),
    )

    onChange?.(provider.provider)

    if (results.some((result) => result.status === 'rejected'))
      toast.error(t(($) => $['api.actionFailed'], { ns: 'common' }))
  }

  return (
    <Dialog<ModelItem>
      actionsRef={dialogActionsRef}
      disablePointerDismissal
      onOpenChange={(open, details) => {
        if (!open && details.reason !== 'imperative-action' && queryClient.isMutating(saveFilter))
          details.cancel()
      }}
    >
      {({ payload: selectedModel }) => (
        <>
          <div className="rounded-b-xl px-2 pb-2">
            <div className="rounded-lg bg-components-panel-bg py-1">
              <div className="flex items-center ps-1 pe-0.75">
                <span className="me-2 flex shrink-0 items-center">
                  <button
                    type="button"
                    className="inline-flex h-6 items-center rounded-lg border-none bg-transparent ps-1 pe-1.5 system-xs-medium text-text-tertiary outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                    aria-expanded="true"
                    onClick={() => onCollapse()}
                  >
                    {t(($) => $['modelProvider.modelsNum'], {
                      ns: 'modelProvider',
                      num: models.length,
                    })}
                    <span className="me-0.5 i-ri-arrow-right-s-line size-4 rotate-90" />
                  </button>
                </span>
                {canConfigureModels && (disabledModels.length > 0 || isConfigurable) && (
                  <div className="flex grow items-center justify-end gap-1">
                    {disabledModels.length > 0 && (
                      <button
                        type="button"
                        className="inline-flex h-6 items-center rounded-lg border-none bg-transparent px-1.5 system-xs-medium text-text-tertiary outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:cursor-not-allowed disabled:opacity-60"
                        disabled={isEnablingAll}
                        onClick={() => void enableAllModels()}
                      >
                        {t(($) => $['modelProvider.enableAllModels'], { ns: 'modelProvider' })}
                      </button>
                    )}
                    {isConfigurable && <CustomModelActions provider={provider} />}
                  </div>
                )}
              </div>
              {models.map((model) => (
                <ModelListItem
                  key={getModelKey(model)}
                  model={model}
                  provider={provider}
                  isConfigurable={isConfigurable}
                  onChange={onChange}
                />
              ))}
            </div>
          </div>
          <DialogContent className="w-160">
            {selectedModel && (
              <Suspense
                fallback={<ModelLoadBalancingLoading provider={provider} model={selectedModel} />}
              >
                <ModelLoadBalancingSession
                  key={getModelKey(selectedModel)}
                  provider={provider}
                  model={selectedModel}
                  onSaved={() => onChange?.(provider.provider)}
                  onClose={() => dialogActionsRef.current?.close()}
                />
              </Suspense>
            )}
          </DialogContent>
        </>
      )}
    </Dialog>
  )
}
