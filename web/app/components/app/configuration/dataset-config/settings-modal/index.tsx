import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { RetrievalConfig } from '@/types/app'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DrawerTitle } from '@langgenius/dify-ui/drawer'
import { Input } from '@langgenius/dify-ui/input'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useMutation, useQuery } from '@tanstack/react-query'
import { isEqual } from 'es-toolkit/predicate'
import { useQueryState } from 'nuqs'
import { useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/components/app/configuration/toast'
import {
  isReRankModelSelected,
  normalizeRetrievalConfigForSave,
} from '@/app/components/datasets/common/check-rerank-model'
import { toRetrievalConfig } from '@/app/components/datasets/dataset-fields'
import IndexMethod from '@/app/components/datasets/settings/index-method'
import PermissionSelector from '@/app/components/datasets/settings/permission-selector'
import { checkShowMultiModalTip } from '@/app/components/datasets/settings/utils'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { ModelSelector } from '@/app/components/header/account-setting/model-provider-page/model-selector'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import { useDocLink } from '@/context/i18n'
import { IndexingType } from '@/models/datasets'
import { PermissionLevel } from '@/models/permission'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { RetrievalChangeTip, RetrievalSection } from './retrieval-section'

type SettingsModalProps = {
  currentDataset: DatasetDetailWithPartialMembersResponse
  height?: string
  onCancel: () => void
  onSave: (newDataset: DatasetDetailWithPartialMembersResponse) => void
}

const rowClass = `
  flex justify-between py-4 flex-wrap gap-y-2
`

const labelClass = `
  flex w-[168px] shrink-0
`

const SettingsModal = ({
  currentDataset,
  height = 'calc(100vh - 72px)',
  onCancel,
  onSave,
}: SettingsModalProps) => {
  const { data: embeddingModelList = [] } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.textEmbedding } },
      select: (response) => response.data,
    }),
  )
  const { data: rerankModelList = [] } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.rerank } },
      select: (response) => response.data,
    }),
  )
  const { t } = useTranslation(['datasetSettings', 'appDebug', 'common'])
  const docLink = useDocLink()
  const ref = useRef(null)
  const nameInputId = useId()
  const isExternal = currentDataset.provider === 'external'
  const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)
  const [loading, setLoading] = useState(false)
  // The save handler reports the failure itself.
  const { mutateAsync: updateDataset } = useMutation(
    consoleQuery.datasets.byDatasetId.patch.mutationOptions({ meta: { errorToast: false } }),
  )
  const [localeCurrentDataset, setLocaleCurrentDataset] = useState({ ...currentDataset })
  const [topK, setTopK] = useState(localeCurrentDataset.external_retrieval_model?.top_k ?? 2)
  const [scoreThreshold, setScoreThreshold] = useState(
    localeCurrentDataset.external_retrieval_model?.score_threshold ?? 0.5,
  )
  const [scoreThresholdEnabled, setScoreThresholdEnabled] = useState(
    localeCurrentDataset.external_retrieval_model?.score_threshold_enabled ?? false,
  )
  const [selectedMemberIDs, setSelectedMemberIDs] = useState<string[]>(
    currentDataset.partial_member_list || [],
  )
  const { data: memberList = [] } = useQuery(
    consoleQuery.workspaces.current.members.get.queryOptions({
      input: {},
      select: (data): AccountWithRoleResponse[] => data.accounts ?? [],
    }),
  )

  const [indexMethod, setIndexMethod] = useState(currentDataset.indexing_technique ?? undefined)
  const [retrievalConfig, setRetrievalConfig] = useState<RetrievalConfig>(() =>
    toRetrievalConfig(currentDataset.retrieval_model_dict),
  )
  const [keywordNumber, setKeywordNumber] = useState(currentDataset.keyword_number ?? 10)

  const handleValueChange = (type: string, value: string) => {
    setLocaleCurrentDataset({ ...localeCurrentDataset, [type]: value })
  }
  const [isHideChangedTip, setIsHideChangedTip] = useState(false)
  const isRetrievalChanged =
    !isEqual(retrievalConfig, toRetrievalConfig(localeCurrentDataset.retrieval_model_dict)) ||
    indexMethod !== (localeCurrentDataset.indexing_technique ?? undefined)

  const handleSettingsChange = (data: {
    top_k?: number
    score_threshold?: number
    score_threshold_enabled?: boolean
  }) => {
    if (data.top_k !== undefined) setTopK(data.top_k)
    if (data.score_threshold !== undefined) setScoreThreshold(data.score_threshold)
    if (data.score_threshold_enabled !== undefined)
      setScoreThresholdEnabled(data.score_threshold_enabled)

    setLocaleCurrentDataset({
      ...localeCurrentDataset,
      external_retrieval_model: {
        top_k: data.top_k ?? topK,
        score_threshold: data.score_threshold ?? scoreThreshold,
        score_threshold_enabled: data.score_threshold_enabled ?? scoreThresholdEnabled,
      },
    })
  }

  const handleSave = async () => {
    if (loading) return
    if (!localeCurrentDataset.name?.trim()) {
      toast.error(t(($) => $['form.nameError'], { ns: 'datasetSettings' }))
      return
    }
    if (
      !isReRankModelSelected({
        rerankModelList,
        retrievalConfig,
        indexMethod,
      })
    ) {
      toast.error(t(($) => $['datasetConfig.rerankModelRequired'], { ns: 'appDebug' }))
      return
    }
    try {
      setLoading(true)
      const { id, name, description, permission } = localeCurrentDataset
      // Hybrid Search renders no rerank on/off switch, so derive `reranking_enable` from the
      // selected rerank model on save. See `normalizeRetrievalConfigForSave` for details.
      const retrievalConfigForSave = normalizeRetrievalConfigForSave(retrievalConfig)
      const requestParams = {
        params: { dataset_id: id },
        body: {
          name,
          description,
          permission,
          indexing_technique: indexMethod,
          keyword_number: keywordNumber,
          retrieval_model: {
            ...retrievalConfigForSave,
            score_threshold: retrievalConfigForSave.score_threshold_enabled
              ? retrievalConfigForSave.score_threshold
              : 0,
          },
          embedding_model: localeCurrentDataset.embedding_model,
          embedding_model_provider: localeCurrentDataset.embedding_model_provider,
          ...(isExternal && {
            external_knowledge_id: currentDataset.external_knowledge_info?.external_knowledge_id,
            external_knowledge_api_id:
              currentDataset.external_knowledge_info?.external_knowledge_api_id,
            external_retrieval_model: {
              top_k: topK,
              score_threshold: scoreThreshold,
              score_threshold_enabled: scoreThresholdEnabled,
            },
          }),
        },
      } as any
      if (permission === PermissionLevel.partialMembers) {
        requestParams.body.partial_member_list = selectedMemberIDs.map((id) => {
          return {
            user_id: id,
            role: memberList.find((member) => member.id === id)?.role,
          }
        })
      }
      await updateDataset(requestParams)
      toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
      onSave({
        ...localeCurrentDataset,
        indexing_technique: indexMethod ?? null,
        retrieval_model_dict: retrievalConfig,
      })
    } catch (error) {
      toast.error(
        getErrorMessage(error) ?? t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
      )
    } finally {
      setLoading(false)
    }
  }

  const showMultiModalTip = useMemo(() => {
    return checkShowMultiModalTip({
      embeddingModel: {
        provider: localeCurrentDataset.embedding_model_provider ?? '',
        model: localeCurrentDataset.embedding_model ?? '',
      },
      rerankingEnable: retrievalConfig.reranking_enable,
      rerankModel: {
        rerankingProviderName: retrievalConfig.reranking_model.reranking_provider_name,
        rerankingModelName: retrievalConfig.reranking_model.reranking_model_name,
      },
      indexMethod,
      embeddingModelList,
      rerankModelList,
    })
  }, [
    localeCurrentDataset.embedding_model,
    localeCurrentDataset.embedding_model_provider,
    retrievalConfig.reranking_enable,
    retrievalConfig.reranking_model,
    indexMethod,
    embeddingModelList,
    rerankModelList,
  ])

  return (
    <div
      className="flex min-h-0 w-full flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl"
      style={{
        height,
      }}
      ref={ref}
    >
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-divider-regular ps-6 pe-5">
        <div className="flex flex-col text-base font-semibold text-text-primary">
          <DrawerTitle className="leading-6">
            {t(($) => $.title, { ns: 'datasetSettings' })}
          </DrawerTitle>
        </div>
        <div className="flex items-center">
          <button
            type="button"
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            onClick={onCancel}
            className="flex size-6 items-center justify-center focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          >
            <span aria-hidden="true" className="i-ri-close-line size-4 text-text-tertiary" />
          </button>
        </div>
      </div>
      {/* Body */}
      <div className="overflow-y-auto border-b border-divider-regular p-6 pt-5 pb-17">
        <div className={cn(rowClass, 'items-center')}>
          <div className={labelClass}>
            <label htmlFor={nameInputId} className="system-sm-semibold text-text-secondary">
              {t(($) => $['form.name'], { ns: 'datasetSettings' })}
            </label>
          </div>
          <Input
            id={nameInputId}
            value={localeCurrentDataset.name}
            onValueChange={(value) => handleValueChange('name', value)}
            className="block h-9"
            placeholder={t(($) => $['form.namePlaceholder'], { ns: 'datasetSettings' })}
          />
        </div>
        <div className={cn(rowClass)}>
          <div className={labelClass}>
            <div className="system-sm-semibold text-text-secondary">
              {t(($) => $['form.desc'], { ns: 'datasetSettings' })}
            </div>
          </div>
          <div className="w-full">
            <Textarea
              aria-label={t(($) => $['form.desc'], { ns: 'datasetSettings' })}
              value={localeCurrentDataset.description || ''}
              onValueChange={(value) => handleValueChange('description', value)}
              className="resize-none"
              placeholder={t(($) => $['form.descPlaceholder'], { ns: 'datasetSettings' })}
            />
          </div>
        </div>
        <div className={rowClass}>
          <div className={labelClass}>
            <div className="system-sm-semibold text-text-secondary">
              {t(($) => $['form.permissions'], { ns: 'datasetSettings' })}
            </div>
          </div>
          <div className="w-full">
            <PermissionSelector
              disabled={!localeCurrentDataset?.embedding_available}
              permission={localeCurrentDataset.permission}
              value={selectedMemberIDs}
              onChange={(v) => handleValueChange('permission', v!)}
              onMemberSelect={setSelectedMemberIDs}
              memberList={memberList}
            />
          </div>
        </div>
        {!!(currentDataset && currentDataset.indexing_technique) && (
          <div className={cn(rowClass)}>
            <div className={labelClass}>
              <div className="system-sm-semibold text-text-secondary">
                {t(($) => $['form.indexMethod'], { ns: 'datasetSettings' })}
              </div>
            </div>
            <div className="grow">
              <IndexMethod
                disabled={!localeCurrentDataset?.embedding_available}
                value={indexMethod}
                onChange={setIndexMethod}
                currentValue={currentDataset.indexing_technique ?? undefined}
                keywordNumber={keywordNumber}
                onKeywordNumberChange={setKeywordNumber}
              />
            </div>
          </div>
        )}
        {indexMethod === IndexingType.QUALIFIED && (
          <div className={cn(rowClass)}>
            <div className={labelClass}>
              <div className="system-sm-semibold text-text-secondary">
                {t(($) => $['form.embeddingModel'], { ns: 'datasetSettings' })}
              </div>
            </div>
            <div className="w-full">
              <div className="h-8 w-full rounded-lg bg-components-input-bg-normal opacity-60">
                <ModelSelector
                  disabled
                  value={{
                    provider: localeCurrentDataset.embedding_model_provider ?? '',
                    model: localeCurrentDataset.embedding_model ?? '',
                  }}
                  models={embeddingModelList}
                />
              </div>
              <div className="mt-2 w-full text-xs/6 text-text-tertiary">
                {t(($) => $['form.embeddingModelTip'], { ns: 'datasetSettings' })}
                <button
                  type="button"
                  className="border-none bg-transparent p-0 text-start text-text-accent focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
                  onClick={() => setSettingsDestination('provider')}
                >
                  {t(($) => $['form.embeddingModelTipLink'], { ns: 'datasetSettings' })}
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Retrieval Method Config */}
        {isExternal ? (
          <RetrievalSection
            isExternal
            rowClass={rowClass}
            labelClass={labelClass}
            t={t}
            topK={topK}
            scoreThreshold={scoreThreshold}
            scoreThresholdEnabled={scoreThresholdEnabled}
            onExternalSettingChange={handleSettingsChange}
            currentDataset={currentDataset}
          />
        ) : (
          <RetrievalSection
            isExternal={false}
            rowClass={rowClass}
            labelClass={labelClass}
            t={t}
            indexMethod={indexMethod}
            retrievalConfig={retrievalConfig}
            showMultiModalTip={showMultiModalTip}
            onRetrievalConfigChange={setRetrievalConfig}
            docLink={docLink}
          />
        )}
      </div>
      <RetrievalChangeTip
        visible={isRetrievalChanged && !isHideChangedTip}
        message={t(($) => $['datasetConfig.retrieveChangeTip'], { ns: 'appDebug' })}
        onDismiss={() => setIsHideChangedTip(true)}
      />

      <div className="sticky bottom-0 z-5 flex w-full justify-end border-t border-divider-regular bg-background-section px-6 py-4">
        <Button onClick={onCancel} className="me-2">
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </Button>
        <Button variant="primary" disabled={loading} onClick={handleSave}>
          {t(($) => $['operation.save'], { ns: 'common' })}
        </Button>
      </div>
    </div>
  )
}

export default SettingsModal
