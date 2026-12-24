import type { Type } from '../nodes/llm/types'
import type { Node, NodeOutPutVar, ValueSelector, Var } from '@/app/components/workflow/types'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import {
  getVarType,
  toNodeAvailableVars,
} from '@/app/components/workflow/nodes/_base/components/variable/utils'
import { consoleQuery } from '@/service/console'
import useMatchSchemaType from '../nodes/_base/components/variable/use-match-schema-type'
import { useStore } from '../store/workflow'
import { useWorkflowGraphSnapshot } from './use-workflow'

export const useWorkflowVariables = () => {
  const { t } = useTranslation(['workflow'] as const)
  const conversationVariables = useStore((s) => s.conversationVariables)
  const environmentVariables = useStore((s) => s.environmentVariables)
  const ragPipelineVariables = useStore((s) => s.ragPipelineVariables)
  const dataSourceList = useStore((s) => s.dataSourceList)
  const { schemaTypeDefinitions } = useMatchSchemaType()

  const { data: buildInTools } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const { data: customTools } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({ select: selectToolsWithProvider }),
  )
  const { data: workflowTools } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({ select: selectToolsWithProvider }),
  )

  const getNodeAvailableVars = useCallback(
    ({
      parentNode,
      beforeNodes,
      isChatflow,
      filterVar,
      hideEnv,
      hideChatVar,
    }: {
      parentNode?: Node | null
      beforeNodes: Node[]
      isChatflow: boolean
      filterVar: (payload: Var, selector: ValueSelector) => boolean
      hideEnv?: boolean
      hideChatVar?: boolean
    }): NodeOutPutVar[] => {
      return toNodeAvailableVars({
        parentNode,
        t,
        beforeNodes,
        isChatflow,
        environmentVariables: hideEnv ? [] : environmentVariables,
        conversationVariables: isChatflow && !hideChatVar ? conversationVariables : [],
        ragVariables: ragPipelineVariables,
        filterVar,
        allPluginInfoList: {
          buildInTools: buildInTools || [],
          customTools: customTools || [],
          workflowTools: workflowTools || [],
          mcpTools: mcpTools || [],
          dataSourceList: dataSourceList || [],
        },
        schemaTypeDefinitions,
      })
    },
    [
      t,
      conversationVariables,
      environmentVariables,
      ragPipelineVariables,
      dataSourceList,
      schemaTypeDefinitions,
      buildInTools,
      customTools,
      workflowTools,
      mcpTools,
    ],
  )

  const getCurrentVariableType = useCallback(
    ({
      parentNode,
      valueSelector,
      isIterationItem,
      isLoopItem,
      availableNodes,
      isChatflow,
      isConstant,
      preferSchemaType,
    }: {
      valueSelector: ValueSelector
      parentNode?: Node | null
      isIterationItem?: boolean
      isLoopItem?: boolean
      availableNodes: any[]
      isChatflow: boolean
      isConstant?: boolean
      preferSchemaType?: boolean
    }) => {
      return getVarType({
        parentNode,
        valueSelector,
        isIterationItem,
        isLoopItem,
        availableNodes,
        isChatflow,
        isConstant,
        environmentVariables,
        conversationVariables,
        ragVariables: ragPipelineVariables,
        allPluginInfoList: {
          buildInTools: buildInTools || [],
          customTools: customTools || [],
          workflowTools: workflowTools || [],
          mcpTools: mcpTools || [],
          dataSourceList: dataSourceList ?? [],
        },
        schemaTypeDefinitions,
        preferSchemaType,
      })
    },
    [
      conversationVariables,
      environmentVariables,
      ragPipelineVariables,
      dataSourceList,
      schemaTypeDefinitions,
      buildInTools,
      customTools,
      workflowTools,
      mcpTools,
    ],
  )

  return {
    getNodeAvailableVars,
    getCurrentVariableType,
  }
}

export const useWorkflowVariableType = () => {
  const { nodes } = useWorkflowGraphSnapshot()
  const { getCurrentVariableType } = useWorkflowVariables()

  const isChatflow = useAtomValue(isChatflowAtom)

  const getVarType = useCallback(
    ({ nodeId, valueSelector }: { nodeId: string; valueSelector: ValueSelector }) => {
      const node = nodes.find((node) => node.id === nodeId)
      const iterationNode = node?.data.isInIteration
        ? nodes.find(({ id }) => id === node.parentId)
        : null
      const availableNodes = [node]

      const type = getCurrentVariableType({
        parentNode: iterationNode,
        valueSelector,
        availableNodes,
        isChatflow,
        isConstant: false,
      })
      return type as unknown as Type
    },
    [nodes, getCurrentVariableType, isChatflow],
  )

  return getVarType
}
