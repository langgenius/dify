import { useSessionStorage } from 'foxact/use-session-storage'

type ImproveInstructionKeyParams = {
  flowId?: string
  nodeId?: string
  editorId?: string
  isBasicMode?: boolean
}

const getImproveInstructionKey = ({
  flowId,
  nodeId,
  editorId,
  isBasicMode,
}: ImproveInstructionKeyParams) =>
  `improve-instruction-${flowId}${isBasicMode ? '' : `-${nodeId}${editorId ? `-${editorId}` : ''}`}`

const useImproveInstructionStorage = (params: ImproveInstructionKeyParams) =>
  useSessionStorage<string>(getImproveInstructionKey(params))

export { useImproveInstructionStorage }
