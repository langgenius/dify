import type { KnowledgeRetrievalNodeType } from '../types'
import type { ValueSelector } from '@/app/components/workflow/types'
import { produce } from 'immer'
import { useEffect, useRef } from 'react'
import { RETRIEVE_TYPE } from '@/types/app'
import { normalizeValueSelector } from '../../_base/components/variable/node-used-vars'

type Params = {
  inputs: KnowledgeRetrievalNodeType
  doSetInputs: (inputs: KnowledgeRetrievalNodeType) => void
}

const normalizeInputs = (nextInputs: KnowledgeRetrievalNodeType) => {
  return produce(nextInputs, (draft) => {
    draft.query_variable_selector = normalizeValueSelector(nextInputs.query_variable_selector)
    draft.query_attachment_selector = normalizeValueSelector(nextInputs.query_attachment_selector)
    if (nextInputs.retrieval_mode === RETRIEVE_TYPE.multiWay) delete draft.single_retrieval_config
    else delete draft.multiple_retrieval_config
  })
}

const useKnowledgeInputManager = ({ inputs, doSetInputs }: Params) => {
  const inputRef = useRef(inputs)

  useEffect(() => {
    inputRef.current = inputs
  }, [inputs])

  const setInputs = (nextInputs: KnowledgeRetrievalNodeType) => {
    const normalizedInputs = normalizeInputs(nextInputs)
    doSetInputs(normalizedInputs)
    inputRef.current = normalizedInputs
  }

  const handleQueryVarChange = (newVar: ValueSelector | string) => {
    const nextInputs = produce(inputRef.current, (draft) => {
      draft.query_variable_selector = normalizeValueSelector(newVar)
    })
    setInputs(nextInputs)
  }

  const handleQueryAttachmentChange = (newVar: ValueSelector | string) => {
    const nextInputs = produce(inputRef.current, (draft) => {
      draft.query_attachment_selector = normalizeValueSelector(newVar)
    })
    setInputs(nextInputs)
  }

  return {
    inputRef,
    setInputs,
    handleQueryVarChange,
    handleQueryAttachmentChange,
  }
}

export default useKnowledgeInputManager
