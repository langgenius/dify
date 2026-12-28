import type { SchemaDefinitionItemResponse } from '@dify/contracts/api/console/spec/types.gen'
import type { Node, WorkflowPluginCatalogs } from '@/app/components/workflow/types'
import type { NodeWithVar, VarInInspect } from '@/types/workflow'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useMemo } from 'react'
import { useStoreApi } from 'reactflow'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import { useStore, useWorkflowStore } from '@/app/components/workflow/store/workflow'
import useNodes from '@/app/components/workflow/store/workflow/use-nodes'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { fetchAllInspectVars } from '@/service/workflow'
import {
  conversationVarValuesQueryOptions,
  sysVarValuesQueryOptions,
} from '@/service/workflow-queries'
import useMatchSchemaType from '../nodes/_base/components/variable/use-match-schema-type'
import { toNodeOutputVars } from '../nodes/_base/components/variable/utils'
import { getWorkflowToolCollectionNeeds } from '../utils/tool-provider'
import { useNodesInteractionsWithoutSync } from './use-nodes-interactions-without-sync'

export const useSetWorkflowVarsWithValue = () => {
  const resource = useAtomValue(editorResourceAtom)
  const workflowStore = useWorkflowStore()
  const store = useStoreApi()
  const queryClient = useQueryClient()
  const invalidateConversationVarValues = useCallback(
    () => invalidateQueryKeys(queryClient, [conversationVarValuesQueryOptions(resource).queryKey]),
    [queryClient, resource],
  )
  const invalidateSysVarValues = useCallback(
    () => invalidateQueryKeys(queryClient, [sysVarValuesQueryOptions(resource).queryKey]),
    [queryClient, resource],
  )
  const { handleCancelAllNodeSuccessStatus } = useNodesInteractionsWithoutSync()
  const { schemaTypeDefinitions } = useMatchSchemaType()
  const nodes = useNodes()
  const toolNeeds = useMemo(() => getWorkflowToolCollectionNeeds(nodes), [nodes])
  const { data: buildInTools } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      enabled: toolNeeds.buildIn,
      select: selectToolsWithProvider,
    }),
  )
  const { data: customTools } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({
      enabled: toolNeeds.custom,
      select: selectToolsWithProvider,
    }),
  )
  const { data: workflowTools } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      enabled: toolNeeds.workflow,
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({
      enabled: toolNeeds.mcp,
      select: selectToolsWithProvider,
    }),
  )
  const dataSourceList = useStore((s) => s.dataSourceList)

  const allPluginInfoList = useMemo(() => {
    return {
      buildInTools: buildInTools || [],
      customTools: customTools || [],
      workflowTools: workflowTools || [],
      mcpTools: mcpTools || [],
      dataSourceList: dataSourceList || [],
    }
  }, [buildInTools, customTools, workflowTools, mcpTools, dataSourceList])

  const setInspectVarsToStore = useCallback(
    (
      inspectVars: VarInInspect[],
      passedInAllPluginInfoList?: WorkflowPluginCatalogs,
      passedInSchemaTypeDefinitions?: SchemaDefinitionItemResponse[],
    ) => {
      const { setNodesWithInspectVars } = workflowStore.getState()
      const { getNodes } = store.getState()

      const nodeArr = getNodes()
      const allNodesOutputVars = toNodeOutputVars(
        nodeArr,
        false,
        () => true,
        [],
        [],
        [],
        passedInAllPluginInfoList || allPluginInfoList,
        passedInSchemaTypeDefinitions || schemaTypeDefinitions,
      )

      const nodesKeyValue: Record<string, Node> = {}
      nodeArr.forEach((node) => {
        nodesKeyValue[node.id] = node
      })

      const withValueNodeIds: Record<string, boolean> = {}
      inspectVars.forEach((varItem) => {
        const nodeId = varItem.selector[0]

        const node = nodesKeyValue[nodeId!]
        if (!node) return
        withValueNodeIds[nodeId!] = true
      })
      const withValueNodes = Object.keys(withValueNodeIds).map((nodeId) => {
        return nodesKeyValue[nodeId]
      })

      const res: NodeWithVar[] = withValueNodes.map((node) => {
        const nodeId = node!.id
        const varsUnderTheNode = inspectVars.filter((varItem) => {
          return varItem.selector[0] === nodeId
        })
        const nodeVar = allNodesOutputVars.find((item) => item.nodeId === nodeId)

        const nodeWithVar = {
          nodeId,
          nodePayload: node!.data,
          nodeType: node!.data.type,
          title: node!.data.title,
          vars: varsUnderTheNode.map((item) => {
            const schemaType = nodeVar
              ? nodeVar.vars.find((v) => v.variable === item.name)?.schemaType
              : ''
            return {
              ...item,
              schemaType,
            }
          }),
          isSingRunRunning: false,
          isValueFetched: false,
        }
        return nodeWithVar
      })
      setNodesWithInspectVars(res)
    },
    [workflowStore, store, allPluginInfoList, schemaTypeDefinitions],
  )

  const fetchInspectVars = useCallback(
    async (params: {
      passInVars?: boolean
      vars?: VarInInspect[]
      passedInAllPluginInfoList?: WorkflowPluginCatalogs
      passedInSchemaTypeDefinitions?: SchemaDefinitionItemResponse[]
    }) => {
      const { passInVars, vars, passedInAllPluginInfoList, passedInSchemaTypeDefinitions } = params
      invalidateConversationVarValues()
      invalidateSysVarValues()
      let data: VarInInspect[]
      try {
        data = passInVars ? vars! : await fetchAllInspectVars(resource)
      } catch (error) {
        // Most callers refresh after a run without awaiting; the report marks the error handled,
        // so a caller that reports it too shows nothing more.
        reportRequestError(error)
        throw error
      }
      setInspectVarsToStore(data, passedInAllPluginInfoList, passedInSchemaTypeDefinitions)
      handleCancelAllNodeSuccessStatus() // to make sure clear node output show the unset status
    },
    [
      invalidateConversationVarValues,
      invalidateSysVarValues,
      resource,
      setInspectVarsToStore,
      handleCancelAllNodeSuccessStatus,
    ],
  )

  return {
    fetchInspectVars,
  }
}
