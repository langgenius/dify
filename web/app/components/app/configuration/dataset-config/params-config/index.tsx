'use client'
import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { DatasetConfigs } from '@/models/debug'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { RiEqualizer2Line } from '@remixicon/react'
import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useContext } from 'use-context-selector'
import { toast } from '@/app/components/app/configuration/toast'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import {
  useCurrentProviderAndModel,
  useModelListAndDefaultModelAndCurrentProviderAndModel,
} from '@/app/components/header/account-setting/model-provider-page/hooks'
import { getMultipleRetrievalConfig } from '@/app/components/workflow/nodes/knowledge-retrieval/utils'
import ConfigContext from '@/context/debug-configuration'
import { RerankingModeEnum } from '@/models/datasets'
import { RETRIEVE_TYPE } from '@/types/app'
import ConfigContent from './config-content'

type ParamsConfigProps = {
  disabled?: boolean
  selectedDatasets: DatasetDetailWithPartialMembersResponse[]
}
const ParamsConfig = ({ disabled, selectedDatasets }: ParamsConfigProps) => {
  const { t } = useTranslation(['appDebug', 'common', 'dataset'])
  const { datasetConfigs, setDatasetConfigs, rerankSettingModalOpen, setRerankSettingModalOpen } =
    useContext(ConfigContext)
  const [tempDataSetConfigs, setTempDataSetConfigs] = useState(datasetConfigs)
  const [prevDatasetConfigs, setPrevDatasetConfigs] = useState(datasetConfigs)
  if (prevDatasetConfigs !== datasetConfigs) {
    setPrevDatasetConfigs(datasetConfigs)
    setTempDataSetConfigs(datasetConfigs)
  }

  const {
    modelList: rerankModelList,
    currentModel: rerankDefaultModel,
    currentProvider: rerankDefaultProvider,
  } = useModelListAndDefaultModelAndCurrentProviderAndModel(ModelTypeEnum.rerank)

  const { currentModel: isCurrentRerankModelValid } = useCurrentProviderAndModel(rerankModelList, {
    provider: tempDataSetConfigs.reranking_model?.reranking_provider_name ?? '',
    model: tempDataSetConfigs.reranking_model?.reranking_model_name ?? '',
  })

  const isValid = () => {
    let errMsg = ''
    if (tempDataSetConfigs.retrieval_model === RETRIEVE_TYPE.multiWay) {
      if (
        tempDataSetConfigs.reranking_enable &&
        tempDataSetConfigs.reranking_mode === RerankingModeEnum.RerankingModel &&
        !isCurrentRerankModelValid
      ) {
        errMsg = t(($) => $['datasetConfig.rerankModelRequired'], { ns: 'appDebug' })
      }
    }
    if (errMsg) {
      toast.error(errMsg)
    }
    return !errMsg
  }
  const handleSave = () => {
    if (!isValid()) return
    setDatasetConfigs(tempDataSetConfigs)
    setRerankSettingModalOpen(false)
  }

  const handleSetTempDataSetConfigs = (newDatasetConfigs: DatasetConfigs) => {
    const { datasets, retrieval_model, score_threshold_enabled, ...restConfigs } = newDatasetConfigs

    const retrievalConfig = getMultipleRetrievalConfig(
      {
        top_k: restConfigs.top_k,
        score_threshold: restConfigs.score_threshold,
        reranking_model: restConfigs.reranking_model && {
          provider: restConfigs.reranking_model.reranking_provider_name,
          model: restConfigs.reranking_model.reranking_model_name,
        },
        reranking_mode: restConfigs.reranking_mode,
        weights: restConfigs.weights,
        reranking_enable: restConfigs.reranking_enable,
      },
      selectedDatasets,
      selectedDatasets,
      {
        provider: rerankDefaultProvider?.provider,
        model: rerankDefaultModel?.model,
      },
    )

    setTempDataSetConfigs({
      ...retrievalConfig,
      reranking_model: {
        reranking_provider_name: retrievalConfig.reranking_model?.provider || '',
        reranking_model_name: retrievalConfig.reranking_model?.model || '',
      },
      retrieval_model,
      score_threshold_enabled,
      datasets,
    })
  }

  return (
    <div>
      <Button
        variant="ghost"
        size="small"
        className={cn('h-7', rerankSettingModalOpen && 'bg-components-button-ghost-bg-hover')}
        onClick={() => {
          setRerankSettingModalOpen(true)
        }}
        disabled={disabled}
      >
        <RiEqualizer2Line className="size-3.5" />
        {t(($) => $.retrievalSettings, { ns: 'dataset' })}
      </Button>
      {rerankSettingModalOpen && (
        <Dialog
          open={rerankSettingModalOpen}
          disablePointerDismissal
          onOpenChange={(open) => {
            if (!open) {
              setRerankSettingModalOpen(false)
            }
          }}
        >
          <DialogContent className="w-120 sm:w-132">
            <form
              className="flex flex-col p-6"
              onSubmit={(event) => {
                event.preventDefault()
                handleSave()
              }}
            >
              <ConfigContent
                datasetConfigs={tempDataSetConfigs}
                onChange={handleSetTempDataSetConfigs}
                selectedDatasets={selectedDatasets}
              />

              <div className="mt-6 flex justify-end">
                <Button
                  className="me-2 shrink-0"
                  onClick={() => {
                    setTempDataSetConfigs(datasetConfigs)
                    setRerankSettingModalOpen(false)
                  }}
                >
                  {t(($) => $['operation.cancel'], { ns: 'common' })}
                </Button>
                <Button type="submit" variant="primary" className="shrink-0">
                  {t(($) => $['operation.save'], { ns: 'common' })}
                </Button>
              </div>
            </form>
          </DialogContent>
        </Dialog>
      )}
    </div>
  )
}
export default memo(ParamsConfig)
