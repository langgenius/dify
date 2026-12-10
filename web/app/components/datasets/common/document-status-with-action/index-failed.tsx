'use client'
import { useMutation, useQuery } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { useEffect, useReducer } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import StatusWithAction from './status-with-action'

type Props = {
  datasetId: string
}
type IIndexState = {
  value: string
}
type ActionType = 'retry' | 'success' | 'error'

type IAction = {
  type: ActionType
}
const indexStateReducer = (state: IIndexState, action: IAction) => {
  const actionMap = {
    retry: 'retry',
    success: 'success',
    error: 'error',
  }

  return {
    ...state,
    value: actionMap[action.type] || state.value,
  }
}

const RetryButton = ({ datasetId }: Props) => {
  const { t } = useTranslation(['dataset'])
  const [indexState, dispatch] = useReducer(indexStateReducer, { value: 'success' })
  const {
    data: errorDocs,
    isLoading,
    refetch: refetchErrorDocs,
  } = useQuery(
    consoleQuery.datasets.byDatasetId.errorDocs.get.queryOptions({
      input: { params: { dataset_id: datasetId } },
      enabled: !!datasetId,
    }),
  )

  const { mutateAsync: retryErrorDocs } = useMutation(
    consoleQuery.datasets.byDatasetId.retry.post.mutationOptions(),
  )

  const onRetryErrorDocs = async () => {
    dispatch({ type: 'retry' })
    const document_ids = errorDocs?.data.map((doc) => doc.id) || []
    try {
      await retryErrorDocs({ params: { dataset_id: datasetId }, body: { document_ids } })
      void refetchErrorDocs()
      dispatch({ type: 'success' })
    } catch {
      // The mutation cache already reported the failure.
      dispatch({ type: 'error' })
    }
  }

  useEffect(() => {
    if (errorDocs?.total === 0) dispatch({ type: 'success' })
    else dispatch({ type: 'error' })
  }, [errorDocs?.total])

  if (isLoading || indexState.value === 'success') return null

  return (
    <StatusWithAction
      type="warning"
      description={`${errorDocs?.total} ${t(($) => $.docsFailedNotice, { ns: 'dataset' })}`}
      actionText={t(($) => $.retry, { ns: 'dataset' })}
      disabled={indexState.value === 'retry'}
      onAction={indexState.value === 'error' ? onRetryErrorDocs : noop}
    />
  )
}
export default RetryButton
