import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { KnowledgeRetrievalNodeType } from './types'
import type { NodeProps } from '@/app/components/workflow/types'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { useDatasetsDetailStore } from '../../datasets-detail-store/store'

const Node = ({ data }: NodeProps<KnowledgeRetrievalNodeType>) => {
  const { t } = useTranslation(['workflow'])
  const datasetsDetail = useDatasetsDetailStore((s) => s.datasetsDetail)
  const deletedDatasetIds = useDatasetsDetailStore((s) => s.deletedDatasetIds)
  const datasetIds = data.dataset_ids ?? []
  const selectedDatasets = datasetIds.reduce<DatasetDetailWithPartialMembersResponse[]>(
    (acc, id) => {
      if (datasetsDetail[id]) acc.push(datasetsDetail[id])
      return acc
    },
    [],
  )
  const selectedDeletedIds = datasetIds.filter((id) => deletedDatasetIds.includes(id))

  if (!selectedDatasets.length && !selectedDeletedIds.length) return null

  return (
    <div className="mb-1 px-3 py-1">
      <div className="space-y-0.5">
        {selectedDatasets.map(({ id, name, icon_info }) => {
          const iconInfo = icon_info || {
            icon: '📙',
            icon_type: 'emoji' as const,
            icon_background: '#FFF4ED',
            icon_url: '',
          }
          return (
            <div
              key={id}
              className="flex h-6.5 items-center gap-x-1 rounded-md bg-workflow-block-parma-bg px-1"
            >
              <AppIcon size="xs" className="shrink-0" icon={iconInfo} />
              <div className="w-0 grow truncate system-xs-regular text-text-secondary">{name}</div>
            </div>
          )
        })}
        {selectedDeletedIds.map((id) => (
          <div
            key={id}
            className="flex h-6.5 items-center gap-x-1 rounded-md bg-workflow-block-parma-bg px-1 text-text-warning"
          >
            <span aria-hidden className="i-ri-error-warning-line size-4 shrink-0" />
            <div className="w-0 grow truncate system-xs-regular">
              {t(($) => $['nodes.knowledgeRetrieval.deletedKnowledge'], { ns: 'workflow' })}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

export default memo(Node)
