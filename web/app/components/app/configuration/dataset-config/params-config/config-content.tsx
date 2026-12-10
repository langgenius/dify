'use client'

import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { ModelParameterModalProps } from '@/app/components/header/account-setting/model-provider-page/model-parameter-modal'
import type { ModelConfig } from '@/app/components/workflow/types'
import type { DatasetConfigs } from '@/models/debug'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Separator } from '@langgenius/dify-ui/separator'
import { Switch } from '@langgenius/dify-ui/switch'
import { memo, useCallback, useEffect, useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/components/app/configuration/toast'
import ScoreThresholdItem from '@/app/components/base/param-item/score-threshold-item'
import TopKItem from '@/app/components/base/param-item/top-k-item'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import {
  useCurrentProviderAndModel,
  useModelListAndDefaultModelAndCurrentProviderAndModel,
} from '@/app/components/header/account-setting/model-provider-page/hooks'
import ModelParameterModal from '@/app/components/header/account-setting/model-provider-page/model-parameter-modal'
import { ModelSelector } from '@/app/components/header/account-setting/model-provider-page/model-selector'
import { useSelectedDatasetsMode } from '@/app/components/workflow/nodes/knowledge-retrieval/hooks'
import { RerankingModeEnum } from '@/models/datasets'
import { RETRIEVE_TYPE } from '@/types/app'
import WeightedScore from './weighted-score'

type Props = {
  datasetConfigs: DatasetConfigs
  onChange: (configs: DatasetConfigs, isRetrievalModeChange?: boolean) => void
  selectedDatasets?: DatasetDetailWithPartialMembersResponse[]
  isInWorkflow?: boolean
  preserveRetrievalMode?: boolean
  singleRetrievalModelConfig?: ModelConfig
  onSingleRetrievalModelChange?: ModelParameterModalProps['setModel']
  onSingleRetrievalModelParamsChange?: ModelParameterModalProps['onCompletionParamsChange']
}

const EMPTY_SELECTED_DATASETS: DatasetDetailWithPartialMembersResponse[] = []
const noopModelChange: ModelParameterModalProps['setModel'] = () => {}
const noopParamsChange: ModelParameterModalProps['onCompletionParamsChange'] = () => {}

const ConfigContent = ({
  datasetConfigs,
  onChange,
  isInWorkflow,
  preserveRetrievalMode = false,
  singleRetrievalModelConfig: singleRetrievalConfig = {} as ModelConfig,
  onSingleRetrievalModelChange = noopModelChange,
  onSingleRetrievalModelParamsChange = noopParamsChange,
  selectedDatasets = EMPTY_SELECTED_DATASETS,
}: Props) => {
  const reasoningLabelId = useId()
  const rerankLabelId = useId()
  const rerankOptionLabelId = useId()

  const { t } = useTranslation(['dataset', 'workflow', 'modelProvider'])
  const selectedDatasetsMode = useSelectedDatasetsMode(selectedDatasets)
  const type = datasetConfigs.retrieval_model

  useEffect(() => {
    if (!preserveRetrievalMode && type === RETRIEVE_TYPE.oneWay) {
      onChange(
        {
          ...datasetConfigs,
          retrieval_model: RETRIEVE_TYPE.multiWay,
        },
        isInWorkflow,
      )
    }
  }, [type, datasetConfigs, isInWorkflow, onChange, preserveRetrievalMode])

  const {
    modelList: rerankModelList,
    currentModel: validDefaultRerankModel,
    currentProvider: validDefaultRerankProvider,
  } = useModelListAndDefaultModelAndCurrentProviderAndModel(ModelTypeEnum.rerank)

  /**
   * If reranking model is set and is valid, use the reranking model
   * Otherwise, check if the default reranking model is valid
   */
  const { currentModel: currentRerankModel } = useCurrentProviderAndModel(rerankModelList, {
    provider:
      datasetConfigs.reranking_model?.reranking_provider_name ||
      validDefaultRerankProvider?.provider ||
      '',
    model:
      datasetConfigs.reranking_model?.reranking_model_name || validDefaultRerankModel?.model || '',
  })

  const rerankModel = useMemo(() => {
    return {
      provider_name: datasetConfigs.reranking_model?.reranking_provider_name ?? '',
      model_name: datasetConfigs.reranking_model?.reranking_model_name ?? '',
    }
  }, [datasetConfigs.reranking_model])

  const handleParamChange = (key: string, value: number) => {
    if (key === 'top_k') {
      onChange({
        ...datasetConfigs,
        top_k: value,
      })
    } else if (key === 'score_threshold') {
      onChange({
        ...datasetConfigs,
        score_threshold: value,
      })
    }
  }

  const handleSwitch = (key: string, enable: boolean) => {
    if (key === 'top_k') return

    onChange({
      ...datasetConfigs,
      score_threshold_enabled: enable,
    })
  }

  const handleWeightedScoreChange = (value: { value: number[] }) => {
    const configs = {
      ...datasetConfigs,
      weights: {
        ...datasetConfigs.weights!,
        vector_setting: {
          ...datasetConfigs.weights!.vector_setting,
          vector_weight: value.value[0]!,
        },
        keyword_setting: {
          keyword_weight: value.value[1]!,
        },
      },
    }
    onChange(configs)
  }

  const handleRerankModeChange = (mode: RerankingModeEnum) => {
    if (mode === datasetConfigs.reranking_mode) return

    if (mode === RerankingModeEnum.RerankingModel && !currentRerankModel)
      toast.error(t(($) => $['errorMsg.rerankModelRequired'], { ns: 'workflow' }))

    onChange({
      ...datasetConfigs,
      reranking_mode: mode,
    })
  }

  const model = singleRetrievalConfig // Legacy code, for compatibility, have to keep it

  const rerankingModeOptions = [
    {
      value: RerankingModeEnum.WeightedScore,
      label: t(($) => $['weightedScore.title'], { ns: 'dataset' }),
      tips: t(($) => $['weightedScore.description'], { ns: 'dataset' }),
    },
    {
      value: RerankingModeEnum.RerankingModel,
      label: t(($) => $['modelProvider.rerankModel.key'], { ns: 'modelProvider' }),
      tips: t(($) => $['modelProvider.rerankModel.tip'], { ns: 'modelProvider' }),
    },
  ]

  const showWeightedScore =
    selectedDatasetsMode.allHighQuality && !selectedDatasetsMode.inconsistentEmbeddingModel

  const showWeightedScorePanel =
    showWeightedScore &&
    datasetConfigs.reranking_mode === RerankingModeEnum.WeightedScore &&
    datasetConfigs.weights
  const selectedRerankMode = datasetConfigs.reranking_mode || RerankingModeEnum.RerankingModel

  const canManuallyToggleRerank = useMemo(() => {
    return (
      (selectedDatasetsMode.allInternal && selectedDatasetsMode.allEconomic) ||
      selectedDatasetsMode.allExternal
    )
  }, [
    selectedDatasetsMode.allEconomic,
    selectedDatasetsMode.allExternal,
    selectedDatasetsMode.allInternal,
  ])

  const showRerankModel = useMemo(() => {
    if (!canManuallyToggleRerank) return true

    return datasetConfigs.reranking_enable
  }, [datasetConfigs.reranking_enable, canManuallyToggleRerank])

  const handleManuallyToggleRerank = useCallback(
    (enable: boolean) => {
      if (!currentRerankModel && enable)
        toast.error(t(($) => $['errorMsg.rerankModelRequired'], { ns: 'workflow' }))
      onChange({
        ...datasetConfigs,
        reranking_enable: enable,
      })
    },
    [currentRerankModel, datasetConfigs, onChange, t],
  )

  return (
    <div>
      <div className="system-xl-semibold text-text-primary">
        {t(($) => $.retrievalSettings, { ns: 'dataset' })}
      </div>
      <div className="system-xs-regular text-text-tertiary">
        {t(($) => $.defaultRetrievalTip, { ns: 'dataset' })}
      </div>
      {type === RETRIEVE_TYPE.multiWay && (
        <>
          <div className="my-2 flex flex-col items-center py-1">
            <div className="me-2 mb-2 shrink-0 system-xs-semibold-uppercase text-text-secondary">
              {t(($) => $.rerankSettings, { ns: 'dataset' })}
            </div>
            <Separator decorative variant="gradient" className="m-0" />
          </div>
          {selectedDatasetsMode.inconsistentEmbeddingModel && (
            <div className="mt-4 system-xs-medium text-text-warning">
              {t(($) => $.inconsistentEmbeddingModelTip, { ns: 'dataset' })}
            </div>
          )}
          {selectedDatasetsMode.mixtureInternalAndExternal && (
            <div className="mt-4 system-xs-medium text-text-warning">
              {t(($) => $.mixtureInternalAndExternalTip, { ns: 'dataset' })}
            </div>
          )}
          {selectedDatasetsMode.allExternal && (
            <div className="mt-4 system-xs-medium text-text-warning">
              {t(($) => $.allExternalTip, { ns: 'dataset' })}
            </div>
          )}
          {selectedDatasetsMode.mixtureHighQualityAndEconomic && (
            <div className="mt-4 system-xs-medium text-text-warning">
              {t(($) => $.mixtureHighQualityAndEconomicTip, { ns: 'dataset' })}
            </div>
          )}
          {showWeightedScore && (
            <div className="flex items-center justify-between">
              {rerankingModeOptions.map((option) => (
                <div
                  key={option.value}
                  className={cn(
                    'relative flex h-8 w-[calc((100%-8px)/2)] items-center justify-center rounded-lg border border-components-option-card-option-border bg-components-option-card-option-bg system-sm-medium text-text-secondary',
                    selectedRerankMode === option.value &&
                      'border-[1.5px] border-components-option-card-option-selected-border bg-components-option-card-option-selected-bg text-text-primary',
                  )}
                >
                  <button
                    type="button"
                    id={`${rerankOptionLabelId}-${option.value}`}
                    aria-pressed={selectedRerankMode === option.value}
                    className="truncate rounded-lg border-0 bg-transparent p-0 text-inherit after:absolute after:inset-0 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                    onClick={() => handleRerankModeChange(option.value)}
                  >
                    {option.label}
                  </button>
                  <Infotip>
                    <InfotipTrigger
                      aria-labelledby={`${rerankOptionLabelId}-${option.value}`}
                      className="relative z-1 ms-0.5"
                    />
                    <InfotipContent
                      aria-labelledby={`${rerankOptionLabelId}-${option.value}`}
                      className="w-50"
                    >
                      {option.tips}
                    </InfotipContent>
                  </Infotip>
                </div>
              ))}
            </div>
          )}
          {!showWeightedScorePanel && (
            <div className="mt-2">
              <div className="flex items-center">
                {canManuallyToggleRerank && (
                  <Switch
                    size="md"
                    checked={showRerankModel ?? false}
                    onCheckedChange={handleManuallyToggleRerank}
                  />
                )}
                <div
                  id={rerankLabelId}
                  className="ms-1 system-sm-semibold leading-8 text-text-secondary"
                >
                  {t(($) => $['modelProvider.rerankModel.key'], { ns: 'modelProvider' })}
                </div>
                <Infotip>
                  <InfotipTrigger aria-labelledby={rerankLabelId} className="ms-1" />
                  <InfotipContent aria-labelledby={rerankLabelId} className="w-50">
                    {t(($) => $['modelProvider.rerankModel.tip'], { ns: 'modelProvider' })}
                  </InfotipContent>
                </Infotip>
              </div>
              {showRerankModel && (
                <div>
                  <ModelSelector
                    value={
                      rerankModel && {
                        provider: rerankModel?.provider_name,
                        model: rerankModel?.model_name,
                      }
                    }
                    onValueChange={(v) => {
                      onChange({
                        ...datasetConfigs,
                        reranking_model: {
                          reranking_provider_name: v.provider,
                          reranking_model_name: v.model,
                        },
                      })
                    }}
                    models={rerankModelList}
                  />
                </div>
              )}
            </div>
          )}
          {showWeightedScorePanel && (
            <div className="mt-2 space-y-4">
              <WeightedScore
                value={{
                  value: [
                    datasetConfigs.weights!.vector_setting.vector_weight,
                    datasetConfigs.weights!.keyword_setting.keyword_weight,
                  ],
                }}
                onChange={handleWeightedScoreChange}
              />
              <TopKItem value={datasetConfigs.top_k} onChange={handleParamChange} enable={true} />
              <ScoreThresholdItem
                value={datasetConfigs.score_threshold as number}
                onChange={handleParamChange}
                enable={datasetConfigs.score_threshold_enabled}
                hasSwitch={true}
                onSwitchChange={handleSwitch}
              />
            </div>
          )}
          {!showWeightedScorePanel && (
            <div className="mt-4 space-y-4">
              <TopKItem value={datasetConfigs.top_k} onChange={handleParamChange} enable={true} />
              {showRerankModel && (
                <ScoreThresholdItem
                  value={datasetConfigs.score_threshold as number}
                  onChange={handleParamChange}
                  enable={datasetConfigs.score_threshold_enabled}
                  hasSwitch={true}
                  onSwitchChange={handleSwitch}
                />
              )}
            </div>
          )}
        </>
      )}

      {isInWorkflow && type === RETRIEVE_TYPE.oneWay && (
        <div className="mt-4">
          <div className="flex items-center space-x-0.5">
            <div
              id={reasoningLabelId}
              className="text-[13px] leading-8 font-medium text-text-primary"
            >
              {t(($) => $['modelProvider.systemReasoningModel.key'], { ns: 'modelProvider' })}
            </div>
            <Infotip>
              <InfotipTrigger aria-labelledby={reasoningLabelId} />
              <InfotipContent aria-labelledby={reasoningLabelId}>
                {t(($) => $['modelProvider.systemReasoningModel.tip'], { ns: 'modelProvider' })}
              </InfotipContent>
            </Infotip>
          </div>
          <ModelParameterModal
            isInWorkflow={isInWorkflow}
            popupClassName="w-[387px]!"
            isAdvancedMode={true}
            provider={model?.provider}
            completionParams={model?.completion_params}
            modelId={model?.name}
            setModel={onSingleRetrievalModelChange}
            onCompletionParamsChange={onSingleRetrievalModelParamsChange}
            hideDebugWithMultipleModel
            debugWithMultipleModel={false}
          />
        </div>
      )}
    </div>
  )
}
export default memo(ConfigContent)
