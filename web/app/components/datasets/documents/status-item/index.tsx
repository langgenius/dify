import type { StatusDotStatus } from '@langgenius/dify-ui/status-dot'
import type { OperationName } from '../types'
import type { DocumentDisplayStatus } from '@/models/datasets'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Switch } from '@langgenius/dify-ui/switch'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMutation } from '@tanstack/react-query'
import * as React from 'react'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { isDocumentDisplayStatus } from '@/models/datasets'
import { consoleQuery } from '@/service/console'
import { resolveNextDocumentStatus } from '@/service/console/document-status'
import { asyncRunSafe } from '@/utils'
import { getErrorMessage } from '@/utils/error-message'
import { useIndexStatus } from './hooks'

const STATUS_TEXT_COLOR_MAP: Record<StatusDotStatus, string> = {
  success: 'text-util-colors-green-green-600',
  warning: 'text-util-colors-warning-warning-600',
  error: 'text-util-colors-red-red-600',
  normal: 'text-util-colors-blue-light-blue-light-600',
  disabled: 'text-text-tertiary',
}
type StatusItemProps = {
  status: DocumentDisplayStatus
  reverse?: boolean
  scene?: 'list' | 'detail'
  textCls?: string
  errorMessage?: string
  detail?: {
    enabled: boolean
    archived: boolean
    id: string
  }
  datasetId?: string
  onUpdate?: (operationName?: string) => void
  canEdit?: boolean
}
const StatusItem = ({
  status,
  reverse = false,
  scene = 'list',
  textCls = '',
  errorMessage,
  datasetId = '',
  detail,
  onUpdate,
  canEdit = false,
}: StatusItemProps) => {
  const statusLabelId = React.useId()

  const { t } = useTranslation(['common', 'datasetDocuments'])
  const DOC_INDEX_STATUS_MAP = useIndexStatus()
  const { id = '' } = detail || {}
  const documents = consoleQuery.datasets.byDatasetId.documents
  const {
    mutateAsync: changeDocumentStatus,
    isPending: isChangingStatus,
    variables: statusVariables,
  } = useMutation(
    documents.status.byAction.batch.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: deleteDocuments } = useMutation(
    documents.delete.mutationOptions({ meta: { errorToast: false } }),
  )
  const pendingStatusChangeRef = React.useRef(false)
  const pendingStatusAction = isChangingStatus ? statusVariables?.params.action : undefined
  const optimisticFields = pendingStatusAction
    ? resolveNextDocumentStatus(
        {
          enabled: detail?.enabled,
          archived: detail?.archived,
          display_status: status,
        },
        pendingStatusAction,
      )
    : undefined
  const enabled = optimisticFields?.enabled ?? detail?.enabled ?? false
  const archived = optimisticFields?.archived ?? detail?.archived ?? false
  const effectiveStatus = isDocumentDisplayStatus(optimisticFields?.display_status)
    ? optimisticFields.display_status
    : status
  const localStatus = effectiveStatus.toLowerCase() as keyof typeof DOC_INDEX_STATUS_MAP
  const statusItem = DOC_INDEX_STATUS_MAP[localStatus]
  const onOperate = async (operationName: OperationName) => {
    if (!canEdit) return
    const isStatusMutation = operationName === 'enable' || operationName === 'disable'
    if (isStatusMutation && (pendingStatusChangeRef.current || isChangingStatus)) return
    if (isStatusMutation) pendingStatusChangeRef.current = true

    try {
      const [e] = await asyncRunSafe(
        isStatusMutation
          ? changeDocumentStatus({
              params: { dataset_id: datasetId, action: operationName },
              query: { document_id: [id] },
            })
          : deleteDocuments({ params: { dataset_id: datasetId }, query: { document_id: [id] } }),
      )
      if (!e) {
        onUpdate?.(operationName)
      } else {
        toast.error(
          getErrorMessage(e) ?? t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
        )
      }
    } finally {
      if (isStatusMutation) pendingStatusChangeRef.current = false
    }
  }
  const handleSwitch = (operationName: 'enable' | 'disable') => {
    if (!canEdit || pendingStatusChangeRef.current || isChangingStatus || archived) return
    if (operationName === 'enable' && enabled) return
    if (operationName === 'disable' && !enabled) return
    void onOperate(operationName)
  }
  const embedding = useMemo(() => {
    return ['queuing', 'indexing', 'paused'].includes(localStatus)
  }, [localStatus])
  return (
    <div
      className={cn(
        'flex items-center',
        reverse ? 'flex-row-reverse' : '',
        scene === 'detail' &&
          'me-2 inline-flex rounded-lg border-[0.5px] border-components-button-secondary-border py-2 ps-2.5 pe-2 shadow-xs shadow-shadow-shadow-3 backdrop-blur-[5px]',
      )}
    >
      <StatusDot status={statusItem.status} className={reverse ? 'ms-2' : 'me-2'} />
      <span
        id={statusLabelId}
        className={cn(`${STATUS_TEXT_COLOR_MAP[statusItem.status]} text-sm`, textCls)}
      >
        {statusItem.text}
      </span>
      {errorMessage && (
        <Infotip>
          <InfotipTrigger aria-labelledby={statusLabelId} className="ms-1" />
          <InfotipContent aria-labelledby={statusLabelId} className="max-w-65">
            {errorMessage}
          </InfotipContent>
        </Infotip>
      )}
      {scene === 'detail' && (
        <div className="ms-1.5 flex items-center justify-between">
          <Tooltip disabled={!archived}>
            <TooltipTrigger
              render={
                <span className="flex">
                  <Switch
                    aria-labelledby={statusLabelId}
                    checked={archived ? false : enabled}
                    onCheckedChange={(v) =>
                      !archived && canEdit && handleSwitch(v ? 'enable' : 'disable')
                    }
                    disabled={embedding || archived || !canEdit}
                    size="md"
                  />
                </span>
              }
            />
            <TooltipContent>
              {t(($) => $['list.action.enableWarning'], { ns: 'datasetDocuments' })}
            </TooltipContent>
          </Tooltip>
        </div>
      )}
    </div>
  )
}
export default React.memo(StatusItem)
