import type { ValueSelector } from '../../types'
import type { VarGroupItem, VariableAssignerNodeType } from './types'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useRef, useState } from 'react'
import useNodeCrud from '@/app/components/workflow/nodes/_base/hooks/use-node-crud'
import useInspectVarsCrud from '../../hooks/use-inspect-vars-crud'
import { useNodesReadOnly, useWorkflow } from '../../hooks/use-workflow'
import { useGetAvailableVars } from './hooks'
import {
  addGroup,
  filterVarByType,
  removeGroupByIndex,
  renameGroup,
  toggleGroupEnabled,
  updateNestedVarGroupItem,
  updateRootVarGroupItem,
} from './use-config.helpers'

const useConfig = (id: string, payload: VariableAssignerNodeType) => {
  const { deleteNodeInspectorVars, renameInspectVarName } = useInspectVarsCrud()
  const { nodesReadOnly: readOnly } = useNodesReadOnly()
  const { handleOutVarRenameChange, isVarUsedInNodes, removeUsedVarInNodes } = useWorkflow()

  const { inputs, setInputs } = useNodeCrud<VariableAssignerNodeType>(id, payload)
  const isEnableGroup = !!inputs.advanced_settings?.group_enabled

  // Not Enable Group
  const handleListOrTypeChange = (payload: VarGroupItem) => {
    setInputs(updateRootVarGroupItem(inputs, payload))
  }

  const handleListOrTypeChangeInGroup = (groupId: string) => {
    return (payload: VarGroupItem) => {
      setInputs(updateNestedVarGroupItem(inputs, groupId, payload))
    }
  }

  const getAvailableVars = useGetAvailableVars()

  const [isShowRemoveVarConfirm, setIsShowRemoveVarConfirm] = useState(false)

  const [removedVars, setRemovedVars] = useState<ValueSelector[]>([])
  const [removeType, setRemoveType] = useState<'group' | 'enableChanged'>('group')
  const [removedGroupIndex, setRemovedGroupIndex] = useState<number>(-1)
  const handleGroupRemoved = (groupId: string) => {
    return () => {
      const groups = inputs.advanced_settings?.groups ?? []
      const index = groups.findIndex((item) => item.groupId === groupId)
      if (index < 0) return

      const groupName = groups[index]!.group_name
      if (isVarUsedInNodes([id, groupName, 'output'])) {
        setIsShowRemoveVarConfirm(true)
        setRemovedVars([[id, groupName, 'output']])
        setRemoveType('group')
        setRemovedGroupIndex(index)
        return
      }
      setInputs(removeGroupByIndex(inputs, index))
    }
  }

  const handleGroupEnabledChange = (enabled: boolean) => {
    const groups = inputs.advanced_settings?.groups ?? []

    if (enabled && groups.length === 0) {
      handleOutVarRenameChange(id, [id, 'output'], [id, 'Group1', 'output'])
    }

    if (!enabled && groups.length > 0) {
      if (groups.length > 1) {
        const useVars = groups.filter(
          (item, index) => index > 0 && isVarUsedInNodes([id, item.group_name, 'output']),
        )
        if (useVars.length > 0) {
          setIsShowRemoveVarConfirm(true)
          setRemovedVars(useVars.map((item) => [id, item.group_name, 'output']))
          setRemoveType('enableChanged')
          return
        }
      }

      handleOutVarRenameChange(id, [id, groups[0]!.group_name, 'output'], [id, 'output'])
    }

    setInputs(toggleGroupEnabled({ inputs, enabled }))
    deleteNodeInspectorVars(id)
  }

  const handleAddGroup = () => {
    setInputs(addGroup(inputs))
    deleteNodeInspectorVars(id)
  }

  // record the first old name value
  const oldNameRef = useRef<Record<string, string>>({})

  const renameTimeout = useTimeout()

  const renameInspectNameWithDebounce = (nodeId: string, newName: string) => {
    renameTimeout.start(500, () => {
      const oldName = oldNameRef.current[nodeId]
      renameInspectVarName(nodeId, oldName!, newName)
      delete oldNameRef.current[nodeId]
    })
  }

  const handleVarGroupNameChange = (groupId: string) => {
    return (name: string) => {
      const groups = inputs.advanced_settings?.groups ?? []
      const index = groups.findIndex((item) => item.groupId === groupId)
      if (index < 0) return

      const oldName = groups[index]!.group_name
      handleOutVarRenameChange(id, [id, oldName, 'output'], [id, name, 'output'])
      setInputs(renameGroup(inputs, groupId, name))
      if (!(id in oldNameRef.current)) oldNameRef.current[id] = oldName
      renameInspectNameWithDebounce(id, name)
    }
  }

  const onRemoveVarConfirm = () => {
    removedVars.forEach((v) => {
      removeUsedVarInNodes(v)
    })
    setIsShowRemoveVarConfirm(false)
    if (removeType === 'group') {
      if (removedGroupIndex >= 0) setInputs(removeGroupByIndex(inputs, removedGroupIndex))
    } else {
      // removeType === 'enableChanged' to enabled
      setInputs(toggleGroupEnabled({ inputs, enabled: false }))
    }
  }

  return {
    readOnly,
    inputs,
    handleListOrTypeChange,
    isEnableGroup,
    handleGroupEnabledChange,
    handleAddGroup,
    handleListOrTypeChangeInGroup,
    handleGroupRemoved,
    handleVarGroupNameChange,
    isShowRemoveVarConfirm,
    hideRemoveVarConfirm: () => setIsShowRemoveVarConfirm(false),
    onRemoveVarConfirm,
    getAvailableVars,
    filterVar: filterVarByType,
  }
}

export default useConfig
