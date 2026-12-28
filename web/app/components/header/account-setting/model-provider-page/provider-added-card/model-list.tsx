import type { ModelProviderSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
import type { ModelItem, ModelProvider } from '../declarations'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { Suspense, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { canConfigureModelsAtom } from '../atoms'
import { ConfigurationMethodEnum } from '../declarations'
import { CustomModelActions } from './custom-model-actions'
import { ModelLoadBalancingSession } from './lazy-model-load-balancing-session'
import ModelListItem from './model-list-item'
import { ModelLoadBalancingLoading } from './model-load-balancing-header'
import { getSortableModelGroups } from './model-order'
import ModelOrderEditor from './model-order-editor'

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

const saveOrderFilter = {
  mutationKey:
    consoleQuery.workspaces.current.modelProviders.byProvider.models.order.patch.mutationKey(),
  exact: true,
}

export default function ModelList({ provider, models, onCollapse, onChange }: ModelListProps) {
  const { t } = useTranslation(['modelProvider'])
  const queryClient = useQueryClient()
  const dialogActionsRef = useRef<DialogActions>(null)
  const sortableModelGroups = useMemo(() => getSortableModelGroups(models), [models])
  const [isModelOrderOpen, setIsModelOrderOpen] = useState(false)
  const canConfigureModels = useAtomValue(canConfigureModelsAtom)
  const isConfigurable = provider.configurate_methods.some(
    (method) => method === ConfigurationMethodEnum.customizableModel,
  )

  return (
    <>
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
                  {isConfigurable && canConfigureModels && (
                    <div className="flex grow justify-end">
                      {sortableModelGroups.length > 0 && (
                        <Button
                          variant="ghost"
                          size="small"
                          className="me-0.5 text-text-tertiary"
                          onClick={() => setIsModelOrderOpen(true)}
                        >
                          <span aria-hidden="true" className="me-1 i-ri-sort-desc size-3.5" />
                          {t(($) => $['modelProvider.modelOrder.sort'], { ns: 'modelProvider' })}
                        </Button>
                      )}
                      <CustomModelActions provider={provider} />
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
      <Dialog
        open={isModelOrderOpen}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          // Don't close mid-save.
          if (!open && queryClient.isMutating(saveOrderFilter)) {
            details.cancel()
            return
          }
          setIsModelOrderOpen(open)
        }}
      >
        <DialogContent className="w-120">
          <ModelOrderEditor
            provider={provider}
            groups={sortableModelGroups}
            onSaved={() => setIsModelOrderOpen(false)}
          />
        </DialogContent>
      </Dialog>
    </>
  )
}
