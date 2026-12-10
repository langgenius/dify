import type { LoopDurationMap, LoopVariableMap, NodeTracing } from '@/types/workflow'
import { useTranslation } from 'react-i18next'
import { LogSubItemTrigger } from '../log-sub-item-trigger'

type LoopLogTriggerProps = {
  nodeInfo: NodeTracing
  onShowLoopResultList: (
    loopResultList: NodeTracing[][],
    loopResultDurationMap: LoopDurationMap,
    loopVariableMap: LoopVariableMap,
  ) => void
}
const LoopLogTrigger = ({ nodeInfo, onShowLoopResultList }: LoopLogTriggerProps) => {
  const { t } = useTranslation(['workflow', 'workflowLogic'])

  const handleOnShowLoopDetail = (e: React.MouseEvent<HTMLButtonElement>) => {
    e.stopPropagation()
    e.nativeEvent.stopImmediatePropagation()
    const loopNodeMeta = nodeInfo.execution_metadata
    const loopDurMap = nodeInfo?.loopDurationMap || loopNodeMeta?.loop_duration_map || {}
    const loopVarMap = loopNodeMeta?.loop_variable_map || {}

    onShowLoopResultList(nodeInfo.details ?? [], loopDurMap, loopVarMap)
  }

  let displayLoopCount = 0
  const loopMap = nodeInfo.execution_metadata?.loop_duration_map
  if (loopMap) displayLoopCount = Object.keys(loopMap).length
  else if (nodeInfo.details?.length) displayLoopCount = nodeInfo.details.length
  else if (nodeInfo.metadata?.loop_length) displayLoopCount = nodeInfo.metadata.loop_length

  const getErrorCount = (details: NodeTracing[][] | undefined) => {
    if (!details || details.length === 0) return 0
    return details.reduce((acc, loop) => {
      if (loop.some((item) => item.status === 'failed')) acc++
      return acc
    }, 0)
  }
  const errorCount = getErrorCount(nodeInfo.details)

  return (
    <LogSubItemTrigger icon="i-custom-vender-workflow-loop" onClick={handleOnShowLoopDetail}>
      {t(($) => $['nodes.loop.loop'], { ns: 'workflowLogic', count: displayLoopCount })}
      {errorCount > 0 && (
        <>
          {t(($) => $['nodes.loop.comma'], { ns: 'workflowLogic' })}
          {t(($) => $['nodes.loop.error'], { ns: 'workflowLogic', count: errorCount })}
        </>
      )}
    </LogSubItemTrigger>
  )
}

export default LoopLogTrigger
