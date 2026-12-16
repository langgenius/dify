import type { NodeTracing } from '@/types/workflow'
import { Badge } from '@langgenius/dify-ui/badge'
import { useTranslation } from 'react-i18next'
import { LogSubItemTrigger } from '../log-sub-item-trigger'

type RetryLogTriggerProps = {
  nodeInfo: NodeTracing
  onShowRetryResultList: (detail: NodeTracing[]) => void
}
const RetryLogTrigger = ({ nodeInfo, onShowRetryResultList }: RetryLogTriggerProps) => {
  const { t } = useTranslation(['workflow'])
  const { retryDetail } = nodeInfo

  const handleShowRetryResultList = (e: React.MouseEvent<HTMLButtonElement>) => {
    e.stopPropagation()
    e.nativeEvent.stopImmediatePropagation()
    onShowRetryResultList(retryDetail || [])
  }

  return (
    <LogSubItemTrigger icon="i-ri-restart-fill" onClick={handleShowRetryResultList}>
      {t(($) => $['nodes.common.retry.retriesLabel'], { ns: 'workflow' })}
      <Badge size="xs">{retryDetail?.length ?? 0}</Badge>
    </LogSubItemTrigger>
  )
}

export default RetryLogTrigger
