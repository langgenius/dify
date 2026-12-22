'use client'
import type { IndexingType } from '@/models/datasets'
import type { RetrievalConfig } from '@/types/app'
import { Button } from '@langgenius/dify-ui/button'
import {
  SheetBody,
  SheetClose,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useQuery } from '@tanstack/react-query'
import { memo, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { isReRankModelSelected } from '@/app/components/datasets/common/check-rerank-model'
import EconomicalRetrievalMethodConfig from '@/app/components/datasets/common/economical-retrieval-method-config'
import RetrievalMethodConfig from '@/app/components/datasets/common/retrieval-method-config'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { toast } from '@/app/notifications'
import { useDatasetDetailContextWithSelector } from '@/context/dataset-detail'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import { checkShowMultiModalTip } from '../settings/utils'

type Props = {
  indexMethod: string
  value: RetrievalConfig
  onSave: (value: RetrievalConfig) => void
}
const ModifyRetrievalModal = ({ indexMethod, value, onSave }: Props) => {
  const { t } = useTranslation(['appDebug', 'common', 'datasetSettings'])
  const docLink = useDocLink()
  const [retrievalConfig, setRetrievalConfig] = useState(value)
  const embeddingModel = useDatasetDetailContextWithSelector(
    (state) => state.dataset?.embedding_model,
  )
  const embeddingModelProvider = useDatasetDetailContextWithSelector(
    (state) => state.dataset?.embedding_model_provider,
  )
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
  const handleSave = () => {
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
    onSave(retrievalConfig)
  }
  const showMultiModalTip = useMemo(() => {
    return checkShowMultiModalTip({
      embeddingModel: {
        provider: embeddingModelProvider ?? '',
        model: embeddingModel ?? '',
      },
      rerankingEnable: retrievalConfig.reranking_enable,
      rerankModel: {
        rerankingProviderName: retrievalConfig.reranking_model.reranking_provider_name,
        rerankingModelName: retrievalConfig.reranking_model.reranking_model_name,
      },
      indexMethod: indexMethod as IndexingType,
      embeddingModelList,
      rerankModelList,
    })
  }, [
    embeddingModelProvider,
    embeddingModel,
    retrievalConfig.reranking_enable,
    retrievalConfig.reranking_model,
    indexMethod,
    embeddingModelList,
    rerankModelList,
  ])
  return (
    <form
      className="flex min-h-0 flex-1 flex-col"
      onSubmit={(event) => {
        event.preventDefault()
        handleSave()
      }}
    >
      <SheetHeader>
        <SheetTitle>
          {t(($) => $['form.retrievalSetting.title'], { ns: 'datasetSettings' })}
        </SheetTitle>
        <p className="system-xs-regular wrap-break-word text-text-tertiary">
          <TextLink
            target="_blank"
            href={docLink('/use-dify/knowledge/create-knowledge/setting-indexing-methods')}
          >
            {t(($) => $['form.retrievalSetting.learnMore'], { ns: 'datasetSettings' })}
          </TextLink>
          {t(($) => $['form.retrievalSetting.description'], { ns: 'datasetSettings' })}
        </p>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>

      <SheetBody>
        <div className="mb-1 text-[13px] leading-6 font-semibold text-text-secondary">
          {t(($) => $['form.retrievalSetting.method'], { ns: 'datasetSettings' })}
        </div>
        {indexMethod === 'high_quality' ? (
          <RetrievalMethodConfig
            value={retrievalConfig}
            onChange={setRetrievalConfig}
            showMultiModalTip={showMultiModalTip}
          />
        ) : (
          <EconomicalRetrievalMethodConfig value={retrievalConfig} onChange={setRetrievalConfig} />
        )}
      </SheetBody>
      <SheetFooter>
        <SheetClose render={<Button />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </SheetClose>
        <Button type="submit" variant="primary">
          {t(($) => $['operation.save'], { ns: 'common' })}
        </Button>
      </SheetFooter>
    </form>
  )
}
export default memo(ModifyRetrievalModal)
