import type {
  AgentLogItemWithChildren,
  IterationDurationMap,
  LoopDurationMap,
  LoopVariableMap,
  NodeTracing,
} from '@/types/workflow'
import { useRef, useState } from 'react'

/**
 * Manage parallel-group collapse state in either controlled or uncontrolled mode.
 */
export const useCollapsedNodes = (
  controlledCollapsedNodes?: ReadonlySet<string>,
  onToggleCollapse?: (id: string) => void,
) => {
  const [localCollapsedNodes, setLocalCollapsedNodes] = useState<Set<string>>(() => new Set())
  const isControlled = controlledCollapsedNodes !== undefined
  const collapsedNodes: ReadonlySet<string> = isControlled
    ? controlledCollapsedNodes
    : localCollapsedNodes

  const toggleCollapse = (id: string) => {
    if (!isControlled) {
      setLocalCollapsedNodes((prev) => {
        const next = new Set(prev)
        if (next.has(id)) next.delete(id)
        else next.add(id)
        return next
      })
    }
    onToggleCollapse?.(id)
  }

  return { collapsedNodes, toggleCollapse }
}

export const useLogs = () => {
  const [showRetryDetail, setShowRetryDetail] = useState(false)
  const setShowRetryDetailTrue = () => setShowRetryDetail(true)
  const setShowRetryDetailFalse = () => setShowRetryDetail(false)
  const [retryResultList, setRetryResultList] = useState<NodeTracing[]>([])
  const handleShowRetryResultList = (detail: NodeTracing[]) => {
    setShowRetryDetail(true)
    setRetryResultList(detail)
  }

  const [showIteratingDetail, setShowIteratingDetail] = useState(false)
  const setShowIteratingDetailTrue = () => setShowIteratingDetail(true)
  const setShowIteratingDetailFalse = () => setShowIteratingDetail(false)
  const [iterationResultList, setIterationResultList] = useState<NodeTracing[][]>([])
  const [iterationResultDurationMap, setIterationResultDurationMap] =
    useState<IterationDurationMap>({})
  const handleShowIterationResultList = (
    detail: NodeTracing[][],
    iterDurationMap: IterationDurationMap,
  ) => {
    setShowIteratingDetail(true)
    setIterationResultList(detail)
    setIterationResultDurationMap(iterDurationMap)
  }

  const [showLoopingDetail, setShowLoopingDetail] = useState(false)
  const setShowLoopingDetailTrue = () => setShowLoopingDetail(true)
  const setShowLoopingDetailFalse = () => setShowLoopingDetail(false)
  const [loopResultList, setLoopResultList] = useState<NodeTracing[][]>([])
  const [loopResultDurationMap, setLoopResultDurationMap] = useState<LoopDurationMap>({})
  const [loopResultVariableMap, setLoopResultVariableMap] = useState<Record<string, any>>({})
  const handleShowLoopResultList = (
    detail: NodeTracing[][],
    loopDurationMap: LoopDurationMap,
    loopVariableMap: LoopVariableMap,
  ) => {
    setShowLoopingDetail(true)
    setLoopResultList(detail)
    setLoopResultDurationMap(loopDurationMap)
    setLoopResultVariableMap(loopVariableMap)
  }

  const [agentOrToolLogItemStack, setAgentOrToolLogItemStack] = useState<
    AgentLogItemWithChildren[]
  >([])
  const agentOrToolLogItemStackRef = useRef(agentOrToolLogItemStack)
  const [agentOrToolLogListMap, setAgentOrToolLogListMap] = useState<
    Record<string, AgentLogItemWithChildren[]>
  >({})
  const agentOrToolLogListMapRef = useRef(agentOrToolLogListMap)
  const handleShowAgentOrToolLog = (detail?: AgentLogItemWithChildren) => {
    if (!detail) {
      setAgentOrToolLogItemStack([])
      agentOrToolLogItemStackRef.current = []
      return
    }
    const { message_id: id, children } = detail
    let currentAgentOrToolLogItemStack = agentOrToolLogItemStackRef.current.slice()
    const index = currentAgentOrToolLogItemStack.findIndex((logItem) => logItem.message_id === id)

    if (index > -1)
      currentAgentOrToolLogItemStack = currentAgentOrToolLogItemStack.slice(0, index + 1)
    else currentAgentOrToolLogItemStack = [...currentAgentOrToolLogItemStack.slice(), detail]

    setAgentOrToolLogItemStack(currentAgentOrToolLogItemStack)
    agentOrToolLogItemStackRef.current = currentAgentOrToolLogItemStack

    if (children) {
      setAgentOrToolLogListMap({
        ...agentOrToolLogListMapRef.current,
        [id]: children,
      })
    }
  }

  return {
    showSpecialResultPanel:
      showRetryDetail ||
      showIteratingDetail ||
      showLoopingDetail ||
      !!agentOrToolLogItemStack.length,
    showRetryDetail,
    setShowRetryDetailTrue,
    setShowRetryDetailFalse,
    retryResultList,
    setRetryResultList,
    handleShowRetryResultList,

    showIteratingDetail,
    setShowIteratingDetailTrue,
    setShowIteratingDetailFalse,
    iterationResultList,
    setIterationResultList,
    iterationResultDurationMap,
    setIterationResultDurationMap,
    handleShowIterationResultList,

    showLoopingDetail,
    setShowLoopingDetailTrue,
    setShowLoopingDetailFalse,
    loopResultList,
    setLoopResultList,
    loopResultDurationMap,
    setLoopResultDurationMap,
    loopResultVariableMap,
    setLoopResultVariableMap,
    handleShowLoopResultList,

    agentOrToolLogItemStack,
    agentOrToolLogListMap,
    handleShowAgentOrToolLog,
  }
}
