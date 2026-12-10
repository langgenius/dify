import type { NodeTracing } from '@/types/workflow'
import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'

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
    <Button
      className="mb-1 flex w-full items-center justify-between"
      variant="tertiary"
      onClick={handleShowRetryResultList}
    >
      <div className="flex items-center">
        <span
          aria-hidden="true"
          className="me-0.5 i-ri-restart-fill size-4 shrink-0 text-components-button-tertiary-text"
        />
        {t(($) => $['nodes.common.retry.retries'], {
          ns: 'workflow',
          num: retryDetail?.length ?? 0,
        })}
      </div>
      <span
        aria-hidden="true"
        className="i-ri-arrow-right-s-line size-4 shrink-0 text-components-button-tertiary-text"
      />
    </Button>
  )
}

export default RetryLogTrigger
