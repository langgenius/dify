import { useTranslation } from 'react-i18next'
import { IndexingType as IndexMethodEnum } from '@/models/datasets'
import { RETRIEVE_METHOD as RetrievalSearchMethodEnum } from '@/types/app'

export const useSettingsDisplay = () => {
  const { t } = useTranslation(['dataset', 'datasetCreation', 'datasetSettings'])

  return {
    [IndexMethodEnum.QUALIFIED]: t(($) => $['stepTwo.qualified'], { ns: 'datasetCreation' }),
    [IndexMethodEnum.ECONOMICAL]: t(($) => $['form.indexMethodEconomy'], { ns: 'datasetSettings' }),
    [RetrievalSearchMethodEnum.semantic]: t(($) => $['retrieval.semantic_search.title'], {
      ns: 'dataset',
    }),
    [RetrievalSearchMethodEnum.fullText]: t(($) => $['retrieval.full_text_search.title'], {
      ns: 'dataset',
    }),
    [RetrievalSearchMethodEnum.hybrid]: t(($) => $['retrieval.hybrid_search.title'], {
      ns: 'dataset',
    }),
    [RetrievalSearchMethodEnum.keywordSearch]: t(($) => $['retrieval.keyword_search.title'], {
      ns: 'dataset',
    }),
  }
}
