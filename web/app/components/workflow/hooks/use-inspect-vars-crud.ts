import type { VarInInspect } from '@/types/workflow'
import { useQuery } from '@tanstack/react-query'
import { produce } from 'immer'
import { useAtomValue } from 'jotai'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import {
  isConversationVar,
  isENV,
  isSystemVar,
} from '@/app/components/workflow/nodes/_base/components/variable/var-prefix'
import {
  conversationVarValuesQueryOptions,
  sysVarValuesQueryOptions,
} from '@/service/workflow-queries'
import { useStore } from '../store/workflow'
import { BlockEnum } from '../types'

const varsAppendStartNodeKeys = ['query', 'files']
const useInspectVarsCrud = () => {
  const partOfNodesWithInspectVars = useStore((s) => s.nodesWithInspectVars)
  const resource = useAtomValue(editorResourceAtom)
  const appResource = resource.kind === 'app' ? resource : undefined
  const { data: conversationVars } = useQuery(conversationVarValuesQueryOptions(appResource))
  const { data: allSystemVars } = useQuery(sysVarValuesQueryOptions(appResource))
  const { varsAppendStartNode, systemVars } = (() => {
    if (allSystemVars?.length === 0) return { varsAppendStartNode: [], systemVars: [] }
    const varsAppendStartNode =
      allSystemVars?.filter(({ name }) => varsAppendStartNodeKeys.includes(name)) || []
    const systemVars =
      allSystemVars?.filter(({ name }) => !varsAppendStartNodeKeys.includes(name)) || []
    return { varsAppendStartNode, systemVars }
  })()
  const nodesWithInspectVars = (() => {
    if (!partOfNodesWithInspectVars || partOfNodesWithInspectVars.length === 0) return []

    const nodesWithInspectVars = produce(partOfNodesWithInspectVars, (draft) => {
      draft.forEach((nodeWithVars) => {
        if (nodeWithVars.nodeType === BlockEnum.Start)
          nodeWithVars.vars = [...nodeWithVars.vars, ...varsAppendStartNode]
      })
    })
    return nodesWithInspectVars
  })()
  // Both are called while rendering, so they read the subscribed nodes and change along with them.
  const hasNodeInspectVars = (nodeId: string) =>
    partOfNodesWithInspectVars.some((node) => node.nodeId === nodeId)
  const hasSetInspectVar = (
    nodeId: string,
    name: string,
    sysVars: VarInInspect[],
    conversationVars: VarInInspect[],
  ) => {
    // Environment variables always have a value.
    if (isENV([nodeId])) return true
    if (isSystemVar([nodeId]))
      return sysVars.some((varItem) => varItem.selector?.[1]?.replace('sys.', '') === name)
    if (isConversationVar([nodeId]))
      return conversationVars.some((varItem) => varItem.selector?.[1] === name)
    return partOfNodesWithInspectVars.some(
      (node) => node.nodeId === nodeId && node.vars.some((varItem) => varItem.name === name),
    )
  }
  const fetchInspectVarValue = useHooksStore((s) => s.fetchInspectVarValue)
  const editInspectVarValue = useHooksStore((s) => s.editInspectVarValue)
  const renameInspectVarName = useHooksStore((s) => s.renameInspectVarName)
  const appendNodeInspectVars = useHooksStore((s) => s.appendNodeInspectVars)
  const deleteInspectVar = useHooksStore((s) => s.deleteInspectVar)
  const deleteNodeInspectorVars = useHooksStore((s) => s.deleteNodeInspectorVars)
  const deleteAllInspectorVars = useHooksStore((s) => s.deleteAllInspectorVars)
  const resetToLastRunVar = useHooksStore((s) => s.resetToLastRunVar)
  const invalidateSysVarValues = useHooksStore((s) => s.invalidateSysVarValues)
  const resetConversationVar = useHooksStore((s) => s.resetConversationVar)
  const invalidateConversationVarValues = useHooksStore((s) => s.invalidateConversationVarValues)

  return {
    conversationVars: conversationVars || [],
    systemVars: systemVars || [],
    nodesWithInspectVars,
    hasNodeInspectVars,
    hasSetInspectVar,
    fetchInspectVarValue,
    editInspectVarValue,
    renameInspectVarName,
    appendNodeInspectVars,
    deleteInspectVar,
    deleteNodeInspectorVars,
    deleteAllInspectorVars,
    resetToLastRunVar,
    invalidateSysVarValues,
    resetConversationVar,
    invalidateConversationVarValues,
  }
}

export default useInspectVarsCrud
