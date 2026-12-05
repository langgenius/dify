import type { ModelProviderSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComponentType, FC } from 'react'
import type { Credential, ModelItem, ModelProvider } from '../declarations'
import type { ModelLoadBalancingModalProps } from './model-load-balancing-modal'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { canConfigureModelsAtom } from '../atoms'
import { ConfigurationMethodEnum, ModelStatusEnum } from '../declarations'
import { useLazyModelProviderDetail, useUpdateModelList } from '../hooks'
import LazyCustomModelActions from './lazy-custom-model-actions'
// import Tab from './tab'
import ModelListItem from './model-list-item'

const ModelLoadBalancingLoadingDialog = ({
  open = true,
  onClose,
}: Pick<ModelLoadBalancingModalProps, 'open' | 'onClose'>) => {
  const { t } = useTranslation(['common', 'modelProvider'])

  return (
    <Dialog open={open} onOpenChange={(nextOpen) => !nextOpen && onClose?.()}>
      <DialogContent className="w-160">
        <DialogHeader>
          <DialogTitle>
            {t(($) => $['modelProvider.auth.configModel'], { ns: 'modelProvider' })}
          </DialogTitle>
        </DialogHeader>
        <DialogBody>
          <div className="flex items-center gap-2 py-8" role="status" aria-busy="true">
            <span
              aria-hidden
              className="i-ri-loader-2-line size-4 animate-spin text-text-tertiary motion-reduce:animate-none"
            />
            <span className="system-sm-regular text-text-secondary">
              {t(($) => $.loading, { ns: 'common' })}
            </span>
          </div>
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}

type ModelListProps = {
  provider: ModelProvider | ModelProviderSummaryResponse
  models: ModelItem[]
  onCollapse: () => void
  onChange?: (provider: string) => void
}

const getModelKey = (model: ModelItem) => `${model.model}-${model.model_type}-${model.fetch_from}`

let ModelLoadBalancingModal: ComponentType<ModelLoadBalancingModalProps> | undefined
let modelLoadBalancingModalPromise: Promise<void> | undefined

const loadModelLoadBalancingModal = () => {
  if (ModelLoadBalancingModal) return Promise.resolve()

  modelLoadBalancingModalPromise ??= import('./model-load-balancing-modal').then(
    ({ default: Modal }) => {
      ModelLoadBalancingModal = Modal
    },
  )

  return modelLoadBalancingModalPromise
}

const ModelList: FC<ModelListProps> = ({ provider, models, onCollapse, onChange }) => {
  const { t } = useTranslation(['common', 'modelProvider'])
  const configurativeMethods = provider.configurate_methods.filter(
    (method) => method !== ConfigurationMethodEnum.fetchFromRemote,
  )
  const canConfigureModels = useAtomValue(canConfigureModelsAtom)
  const isConfigurable = configurativeMethods.includes(ConfigurationMethodEnum.customizableModel)
  const [modelLoadBalancingModalProps, setModelLoadBalancingModalProps] =
    useState<ModelLoadBalancingModalProps | null>(null)
  const [loadingModelKey, setLoadingModelKey] = useState<string | null>(null)
  const [isModelLoadBalancingModalLoading, setIsModelLoadBalancingModalLoading] = useState(false)
  const { loadProviderDetail } = useLazyModelProviderDetail(provider.provider)
  const queryClient = useQueryClient()
  const updateModelList = useUpdateModelList()
  const { mutateAsync: enableModel, isPending: isEnablingAll } = useMutation(
    consoleQuery.workspaces.current.modelProviders.byProvider.models.enable.patch.mutationOptions(),
  )
  const onModifyLoadBalancing = useCallback(
    async (model: ModelItem, credential?: Credential) => {
      if (loadingModelKey) return

      let providerDetail: ModelProvider | undefined
      if ('is_configured' in provider) {
        setLoadingModelKey(getModelKey(model))
        try {
          providerDetail = await loadProviderDetail()
        } finally {
          setLoadingModelKey(null)
        }
      } else {
        providerDetail = provider
      }

      // The loader has already reported why the details are missing.
      if (!providerDetail) return

      setModelLoadBalancingModalProps({
        provider: providerDetail,
        credential,
        configurateMethod: model.fetch_from,
        model,
        open: true,
        onSave: onChange,
      })

      if (ModelLoadBalancingModal) return

      setIsModelLoadBalancingModalLoading(true)
      try {
        await loadModelLoadBalancingModal()
      } catch {
        setModelLoadBalancingModalProps(null)
        toast.error(t(($) => $['api.actionFailed'], { ns: 'common' }))
      } finally {
        setIsModelLoadBalancingModalLoading(false)
      }
    },
    [loadingModelKey, loadProviderDetail, onChange, provider, t],
  )

  const disabledModels = models.filter(
    (model) => model.status === ModelStatusEnum.disabled && !model.deprecated,
  )
  const enableAllModels = useCallback(async () => {
    const results = await Promise.allSettled(
      disabledModels.map((model) =>
        enableModel({
          params: { provider: provider.provider },
          body: { model: model.model, model_type: model.model_type },
        }),
      ),
    )

    queryClient.invalidateQueries({
      queryKey: consoleQuery.workspaces.current.modelProviders.byProvider.models.get.queryKey({
        input: { params: { provider: provider.provider } },
      }),
      exact: true,
      refetchType: 'none',
    })
    new Set(disabledModels.map((model) => model.model_type)).forEach(updateModelList)
    onChange?.(provider.provider)

    if (results.some((result) => result.status === 'rejected'))
      toast.error(t(($) => $['api.actionFailed'], { ns: 'common' }))
  }, [disabledModels, enableModel, onChange, provider.provider, queryClient, t, updateModelList])

  return (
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
            {canConfigureModels && (
              <div className="flex grow items-center justify-end gap-1">
                {disabledModels.length > 0 && (
                  <button
                    type="button"
                    className="inline-flex h-6 cursor-pointer items-center rounded-lg border-none bg-transparent px-1.5 system-xs-medium text-text-tertiary outline-hidden hover:bg-state-base-hover focus-visible:ring-2 focus-visible:ring-state-accent-solid disabled:cursor-not-allowed disabled:opacity-60"
                    disabled={isEnablingAll}
                    onClick={enableAllModels}
                  >
                    {t(($) => $['modelProvider.enableAllModels'], { ns: 'modelProvider' })}
                  </button>
                )}
                {isConfigurable && <LazyCustomModelActions provider={provider} />}
              </div>
            )}
          </div>
          {models.map((model) => (
            <ModelListItem
              key={getModelKey(model)}
              {...{
                model,
                provider,
                isConfigurable,
                isLoadingLoadBalancing: loadingModelKey === getModelKey(model),
                isLoadBalancingDisabled:
                  loadingModelKey !== null && loadingModelKey !== getModelKey(model),
                onChange,
                onModifyLoadBalancing,
              }}
            />
          ))}
        </div>
      </div>
      <ModelLoadBalancingLoadingDialog
        open={isModelLoadBalancingModalLoading && Boolean(modelLoadBalancingModalProps)}
        onClose={() => setModelLoadBalancingModalProps(null)}
      />
      {ModelLoadBalancingModal && modelLoadBalancingModalProps && (
        <ModelLoadBalancingModal
          {...modelLoadBalancingModalProps}
          onClose={() => setModelLoadBalancingModalProps(null)}
        />
      )}
    </>
  )
}

export default ModelList
