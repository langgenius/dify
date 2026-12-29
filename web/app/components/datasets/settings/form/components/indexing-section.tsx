import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { ProviderWithModelsResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { DefaultModel } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type {
  GraphIndexSetting as GraphIndexSettingType,
  SummaryIndexSetting as SummaryIndexSettingType,
} from '@/models/datasets'
import type { RetrievalConfig } from '@/types/app'
import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'
import { Separator } from '@langgenius/dify-ui/separator'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import EconomicalRetrievalMethodConfig from '@/app/components/datasets/common/economical-retrieval-method-config'
import {
  MultimodalRetrievalGuidance,
  MultimodalRetrievalGuidanceLearnMore,
} from '@/app/components/datasets/common/multimodal-retrieval-guidance'
import RetrievalMethodConfig from '@/app/components/datasets/common/retrieval-method-config'
import { ModelSelector } from '@/app/components/header/account-setting/model-provider-page/model-selector'
import { useDocLink } from '@/context/i18n'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { ChunkingMode, IndexingType } from '@/models/datasets'
import { toChunkingMode } from '../../../dataset-fields'
import ChunkStructure from '../../chunk-structure'
import GraphIndexSetting from '../../graph-index-setting'
import IndexMethod from '../../index-method'
import SummaryIndexSetting from '../../summary-index-setting'

const rowClass = 'flex min-w-0 flex-col gap-2 @3xl/settings:flex-row @3xl/settings:gap-x-1'
const labelClass = 'flex shrink-0 flex-col pt-1 @3xl/settings:w-45'

type IndexingSectionProps = {
  currentDataset: DatasetDetailWithPartialMembersResponse | undefined
  indexMethod: IndexingType | undefined
  setIndexMethod: (value: IndexingType | undefined) => void
  keywordNumber: number
  setKeywordNumber: (value: number) => void
  embeddingModel: DefaultModel
  setEmbeddingModel: (value: DefaultModel) => void
  embeddingModelList: ProviderWithModelsResponse[]
  retrievalConfig: RetrievalConfig
  setRetrievalConfig: (value: RetrievalConfig) => void
  summaryIndexSetting: SummaryIndexSettingType | undefined
  handleSummaryIndexSettingChange: (payload: SummaryIndexSettingType) => void
  graphIndexSetting: GraphIndexSettingType | undefined
  handleGraphIndexSettingChange: (payload: GraphIndexSettingType) => void
  showMultiModalTip: boolean
  readonly?: boolean
}

const IndexingSection = ({
  currentDataset,
  indexMethod,
  setIndexMethod,
  keywordNumber,
  setKeywordNumber,
  embeddingModel,
  setEmbeddingModel,
  embeddingModelList,
  retrievalConfig,
  setRetrievalConfig,
  summaryIndexSetting,
  handleSummaryIndexSettingChange,
  graphIndexSetting,
  handleGraphIndexSettingChange,
  showMultiModalTip,
  readonly = false,
}: IndexingSectionProps) => {
  const embeddingChunkingModes: readonly ChunkingMode[] = [
    ChunkingMode.text,
    ChunkingMode.parentChild,
  ]

  const embeddingModelLabelId = useId()
  const { t } = useTranslation(['datasetSettings'])
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const isNonCloudEdition = deploymentEdition === 'COMMUNITY' || deploymentEdition === 'ENTERPRISE'
  const docLink = useDocLink()
  const chunkingMode = toChunkingMode(currentDataset?.doc_form)

  const isShowIndexMethod =
    currentDataset &&
    currentDataset.doc_form !== ChunkingMode.parentChild &&
    currentDataset.indexing_technique &&
    indexMethod

  const showUpgradeWarning =
    currentDataset?.indexing_technique === IndexingType.ECONOMICAL &&
    indexMethod === IndexingType.QUALIFIED

  const showSummaryIndexSetting =
    indexMethod === IndexingType.QUALIFIED &&
    !!chunkingMode &&
    embeddingChunkingModes.includes(chunkingMode) &&
    isNonCloudEdition

  return (
    <>
      {/* Chunk Structure */}
      {!!chunkingMode && (
        <>
          <Separator orientation="horizontal" className="my-1 bg-divider-subtle" />
          <div className={rowClass}>
            <div className="flex shrink-0 flex-col @3xl/settings:w-45">
              <div className="flex h-8 items-center system-sm-semibold text-text-secondary">
                {t(($) => $['form.chunkStructure.title'], { ns: 'datasetSettings' })}
              </div>
              <div className="body-xs-regular text-text-tertiary">
                <TextLink
                  target="_blank"
                  href={docLink('/use-dify/knowledge/create-knowledge/chunking-and-cleaning-text')}
                >
                  {t(($) => $['form.chunkStructure.learnMore'], { ns: 'datasetSettings' })}
                </TextLink>
                {t(($) => $['form.chunkStructure.description'], { ns: 'datasetSettings' })}
              </div>
            </div>
            <div className="min-w-0 grow">
              <ChunkStructure chunkStructure={chunkingMode} />
            </div>
          </div>
        </>
      )}

      {!!(isShowIndexMethod || indexMethod === 'high_quality') && (
        <Separator orientation="horizontal" className="my-1 bg-divider-subtle" />
      )}

      {/* Index Method */}
      {!!isShowIndexMethod && (
        <div className={rowClass}>
          <div className={labelClass}>
            <div className="system-sm-semibold text-text-secondary">
              {t(($) => $['form.indexMethod'], { ns: 'datasetSettings' })}
            </div>
          </div>
          <div className="min-w-0 grow">
            <IndexMethod
              value={indexMethod}
              disabled={!currentDataset?.embedding_available || readonly}
              onChange={setIndexMethod}
              currentValue={currentDataset.indexing_technique ?? undefined}
              keywordNumber={keywordNumber}
              onKeywordNumberChange={setKeywordNumber}
            />
            {showUpgradeWarning && (
              <Alert type="warning" className="mt-2">
                <AlertTitle>
                  {t(($) => $['form.upgradeHighQualityTip'], { ns: 'datasetSettings' })}
                </AlertTitle>
              </Alert>
            )}
          </div>
        </div>
      )}

      {/* Embedding ProviderWithModelsResponse */}
      {indexMethod === IndexingType.QUALIFIED && (
        <div className={rowClass}>
          <div className="flex shrink-0 flex-col pt-1 @3xl/settings:w-45">
            <div id={embeddingModelLabelId} className="system-sm-semibold text-text-secondary">
              {t(($) => $['form.embeddingModel'], { ns: 'datasetSettings' })}
            </div>
            <MultimodalRetrievalGuidanceLearnMore />
          </div>
          <div className="min-w-0 grow">
            <MultimodalRetrievalGuidance
              variant="settings"
              embeddingModel={embeddingModel}
              embeddingModelList={embeddingModelList}
              className="mb-2"
            />
            <ModelSelector
              aria-labelledby={embeddingModelLabelId}
              value={embeddingModel}
              models={embeddingModelList}
              onValueChange={setEmbeddingModel}
              disabled={readonly}
            />
          </div>
        </div>
      )}

      {/* Summary Index Setting */}
      {showSummaryIndexSetting && (
        <>
          <Separator orientation="horizontal" className="my-1 bg-divider-subtle" />
          <SummaryIndexSetting
            entry="dataset-settings"
            summaryIndexSetting={summaryIndexSetting}
            onSummaryIndexSettingChange={handleSummaryIndexSettingChange}
            readonly={readonly}
          />
        </>
      )}

      {/* Knowledge Graph Index Setting.
          External knowledge bases have no documents of their own to extract a
          graph from, so the control would do nothing there. */}
      {!!indexMethod && currentDataset?.provider !== 'external' && (
        <>
          <Separator orientation="horizontal" className="my-1 bg-divider-subtle" />
          <GraphIndexSetting
            graphIndexSetting={graphIndexSetting}
            onGraphIndexSettingChange={handleGraphIndexSettingChange}
            readonly={readonly}
          />
        </>
      )}

      {/* Retrieval Method Config */}
      {indexMethod && currentDataset?.provider !== 'external' && (
        <>
          <Separator orientation="horizontal" className="my-1 bg-divider-subtle" />
          <div className={rowClass}>
            <div className={labelClass}>
              <div className="flex shrink-0 flex-col @3xl/settings:w-45">
                <div className="flex h-7 items-center pt-1 system-sm-semibold text-text-secondary">
                  {t(($) => $['form.retrievalSetting.title'], { ns: 'datasetSettings' })}
                </div>
                <div className="body-xs-regular text-text-tertiary">
                  <TextLink
                    target="_blank"
                    href={docLink('/use-dify/knowledge/create-knowledge/setting-indexing-methods')}
                  >
                    {t(($) => $['form.retrievalSetting.learnMore'], { ns: 'datasetSettings' })}
                  </TextLink>
                  {t(($) => $['form.retrievalSetting.description'], { ns: 'datasetSettings' })}
                </div>
              </div>
            </div>
            <div className="min-w-0 grow">
              {indexMethod === IndexingType.QUALIFIED ? (
                <RetrievalMethodConfig
                  value={retrievalConfig}
                  onChange={setRetrievalConfig}
                  showMultiModalTip={showMultiModalTip}
                  disabled={readonly}
                />
              ) : (
                <EconomicalRetrievalMethodConfig
                  value={retrievalConfig}
                  onChange={setRetrievalConfig}
                  disabled={readonly}
                />
              )}
            </div>
          </div>
        </>
      )}
    </>
  )
}

export default IndexingSection
