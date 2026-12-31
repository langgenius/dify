import type { CommonNodeType } from '@/app/components/workflow/types'
import { useEffect, useRef } from 'react'
import { useNodeDataUpdate } from '../../../hooks/use-node-data-update'

const useNodeCrud = <T>(id: string, data: CommonNodeType<T>) => {
  const { handleNodeDataUpdateWithSyncDraft } = useNodeDataUpdate()
  const updateRef = useRef(handleNodeDataUpdateWithSyncDraft)

  const dataRef = useRef(data)

  useEffect(() => {
    updateRef.current = handleNodeDataUpdateWithSyncDraft
  }, [handleNodeDataUpdateWithSyncDraft])

  useEffect(() => {
    dataRef.current = data
  }, [data])

  // Takes the complete inputs: a key missing from them is removed from the node. Only keys this
  // panel has already seen are removed, so data added elsewhere in the meantime is kept, and
  // `_`-prefixed runtime state stays owned by the canvas.
  const setInputs = (newInputs: CommonNodeType<T>) => {
    const removedKeys = Object.keys(dataRef.current).filter(
      (key) => !key.startsWith('_') && !(key in newInputs),
    )
    dataRef.current = newInputs
    updateRef.current({
      id,
      data: newInputs,
      removedKeys,
    })
  }

  return {
    inputs: data,
    setInputs,
  }
}

export default useNodeCrud
