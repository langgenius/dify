'use client'
import { useMutation, useQuery } from '@tanstack/react-query'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import StatusWithAction from './status-with-action'

type Props = {
  datasetId: string
}

const AutoDisabledDocument = ({ datasetId }: Props) => {
  const { t } = useTranslation(['common', 'dataset'])
  const autoDisableLogsQuery = consoleQuery.datasets.byDatasetId.autoDisableLogs.get.queryOptions({
    input: { params: { dataset_id: datasetId } },
  })
  const { data, isLoading } = useQuery(autoDisableLogsQuery)
  const documentIds = data?.document_ids
  const { mutateAsync: changeDocumentStatus } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions(),
  )
  if (!documentIds?.length || isLoading) return null

  const handleEnableDocuments = async () => {
    await changeDocumentStatus({
      params: { dataset_id: datasetId, action: 'enable' },
      query: { document_id: documentIds },
    })
  }

  return (
    <StatusWithAction
      type="info"
      description={t(($) => $.documentsDisabled, { ns: 'dataset', num: documentIds?.length })}
      actionText={t(($) => $.enable, { ns: 'dataset' })}
      onAction={() => void handleEnableDocuments()}
    />
  )
}
export default memo(AutoDisabledDocument)
