import { isString } from 'es-toolkit/predicate'
import { createSessionStorageItem, createStorageItemFamily } from '@/utils/storage'

type ImproveInstructionKeyParams = {
  flowId?: string
  nodeId?: string
  editorId?: string
  isBasicMode?: boolean
}

const improveInstructionItems = createStorageItemFamily((key: string) =>
  createSessionStorageItem(key, { is: isString }),
)

export const improveInstructionStorage = ({
  flowId,
  nodeId,
  editorId,
  isBasicMode,
}: ImproveInstructionKeyParams) =>
  improveInstructionItems(
    `improve-instruction-${flowId}${isBasicMode ? '' : `-${nodeId}${editorId ? `-${editorId}` : ''}`}`,
  )
