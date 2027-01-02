import type { SortableItem } from './types'
import type { MoreInfo, ValueSelector } from '@/app/components/workflow/types'
import type { InputVar } from '@/models/pipeline'
import { produce } from 'immer'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChangeType } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { useInputFieldPanel } from '../../../../hooks/use-input-field-panel'
import { usePipeline } from '../../../../hooks/use-pipeline'

const VARIABLE_PREFIX = 'rag'
type useFieldListProps = {
  initialInputFields: InputVar[]
  onInputFieldsChange: (value: InputVar[]) => void
  nodeId: string
  allVariableNames: string[]
}
export const useFieldList = ({
  initialInputFields,
  onInputFieldsChange,
  nodeId,
  allVariableNames,
}: useFieldListProps) => {
  const { t } = useTranslation(['datasetPipeline'])
  const { toggleInputFieldEditPanel } = useInputFieldPanel()
  const [inputFields, setInputFields] = useState<InputVar[]>(initialInputFields)
  const inputFieldsRef = useRef<InputVar[]>(inputFields)
  const [removedVar, setRemovedVar] = useState<ValueSelector>([])
  const [removedIndex, setRemoveIndex] = useState(0)
  const { handleInputVarRename, isVarUsedInNodes, removeUsedVarInNodes } = usePipeline()
  const [isShowRemoveVarConfirm, setIsShowRemoveVarConfirm] = useState(false)
  const hideRemoveVarConfirm = () => setIsShowRemoveVarConfirm(false)
  const handleInputFieldsChange = (newInputFields: InputVar[]) => {
    setInputFields(newInputFields)
    inputFieldsRef.current = newInputFields
    onInputFieldsChange(newInputFields)
  }
  const handleListSortChange = (list: SortableItem[]) => {
    const newInputFields = list.map((item) => {
      const { id: _id, chosen: _chosen, selected: _selected, ...filed } = item
      return filed
    })
    handleInputFieldsChange(newInputFields)
  }
  const editingFieldIndex = useRef<number>(-1)
  const handleCloseInputFieldEditor = () => {
    toggleInputFieldEditPanel?.(null)
    editingFieldIndex.current = -1
  }
  const handleRemoveField = (index: number) => {
    const itemToRemove = inputFieldsRef.current[index]
    // Check if the variable is used in other nodes
    if (isVarUsedInNodes([VARIABLE_PREFIX, nodeId, itemToRemove!.variable || ''])) {
      setIsShowRemoveVarConfirm(true)
      setRemovedVar([VARIABLE_PREFIX, nodeId, itemToRemove!.variable || ''])
      setRemoveIndex(index)
      return
    }
    const newInputFields = inputFieldsRef.current.filter((_, i) => i !== index)
    handleInputFieldsChange(newInputFields)
  }
  const onRemoveVarConfirm = () => {
    const newInputFields = inputFieldsRef.current.filter((_, i) => i !== removedIndex)
    handleInputFieldsChange(newInputFields)
    removeUsedVarInNodes(removedVar)
    hideRemoveVarConfirm()
  }
  const handleSubmitField = (data: InputVar, moreInfo?: MoreInfo) => {
    const isDuplicate = allVariableNames.some(
      (name) =>
        name === data.variable &&
        name !== inputFieldsRef.current[editingFieldIndex.current]?.variable,
    )
    if (isDuplicate) {
      toast.error(t(($) => $['inputFieldPanel.error.variableDuplicate'], { ns: 'datasetPipeline' }))
      return
    }
    const newInputFields = produce(inputFieldsRef.current, (draft) => {
      const currentIndex = editingFieldIndex.current
      if (currentIndex === -1) {
        draft.push(data)
        return
      }
      draft[currentIndex] = data
    })
    handleInputFieldsChange(newInputFields)
    // Update variable name in nodes if it has changed
    if (moreInfo?.type === ChangeType.changeVarName)
      handleInputVarRename(
        nodeId,
        [VARIABLE_PREFIX, nodeId, moreInfo.payload?.beforeKey || ''],
        [VARIABLE_PREFIX, nodeId, moreInfo.payload?.afterKey || ''],
      )
    handleCloseInputFieldEditor()
  }
  const handleOpenInputFieldEditor = (id?: string) => {
    const index = inputFieldsRef.current.findIndex((field) => field.variable === id)
    editingFieldIndex.current = index
    toggleInputFieldEditPanel?.({
      onClose: handleCloseInputFieldEditor,
      onSubmit: handleSubmitField,
      initialData: inputFieldsRef.current[index],
    })
  }
  return {
    inputFields,
    handleListSortChange,
    handleRemoveField,
    handleOpenInputFieldEditor,
    isShowRemoveVarConfirm,
    hideRemoveVarConfirm,
    onRemoveVarConfirm,
  }
}
