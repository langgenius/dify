import type {
  Edge,
  Node,
  NodeOutPutVar,
  ValueSelector,
  Var,
  WorkflowPluginCatalogs,
} from '@/app/components/workflow/types'
import { useAtomValue } from 'jotai'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useSnippetDraftStore } from '@/app/components/snippets/draft-store'
import {
  editorResourceKindAtom,
  isChatflowAtom,
} from '@/app/components/workflow/editor-resource/state'
import {
  appendSnippetInputFieldVars,
  filterSnippetSystemVars,
} from '@/app/components/workflow/nodes/_base/hooks/snippet-input-field-vars'
import { BlockEnum } from '@/app/components/workflow/types'
import { useWorkflow, useWorkflowGraphQueries } from './use-workflow'
import { useWorkflowVariables } from './use-workflow-variables'

type Params = {
  onlyLeafNodeVar?: boolean
  hideEnv?: boolean
  hideChatVar?: boolean
  filterVar: (payload: Var, selector: ValueSelector) => boolean
  passedInAvailableNodes?: Node[]
  allPluginInfoList?: Partial<WorkflowPluginCatalogs>
}

const getNodeInfo = (nodeId: string, nodes: Node[]) => {
  const allNodes = nodes
  const node = allNodes.find((n) => n.id === nodeId)
  const isInIteration = !!node?.data.isInIteration
  const isInLoop = !!node?.data.isInLoop
  const parentNodeId = node?.parentId
  const parentNode = allNodes.find((n) => n.id === parentNodeId)
  return {
    node,
    isInIteration,
    isInLoop,
    parentNode,
  }
}

// TODO: loop type?
/** Available variables for every node of the graph that `nodes` and `connections` describe. */
const useNodesAvailableVarList = (
  nodes: Node[],
  connections: readonly Pick<Edge, 'source' | 'target'>[],
  {
    onlyLeafNodeVar,
    filterVar,
    hideEnv = false,
    hideChatVar = false,
    passedInAvailableNodes,
  }: Params = {
    onlyLeafNodeVar: false,
    filterVar: () => true,
  },
) => {
  const { t } = useTranslation(['snippet'])
  const snippetInputFields = useSnippetDraftStore((s) => s.inputFields)
  const { getTreeLeafNodes, getBeforeNodesInSameBranchIncludeParent } = useWorkflowGraphQueries(
    nodes,
    connections,
  )
  const { getNodeAvailableVars } = useWorkflowVariables()
  const isChatflow = useAtomValue(isChatflowAtom)
  const isSnippetFlow = useAtomValue(editorResourceKindAtom) === 'snippet'

  const nodeAvailabilityMap: {
    [key: string]: { availableVars: NodeOutPutVar[]; availableNodes: Node[] }
  } = {}

  nodes.forEach((node) => {
    const nodeId = node.id
    let availableNodes =
      passedInAvailableNodes ||
      (onlyLeafNodeVar ? getTreeLeafNodes(nodeId) : getBeforeNodesInSameBranchIncludeParent(nodeId))
    if (node.data.type === BlockEnum.Loop) availableNodes = [...availableNodes, node]
    const snippetInputFieldAvailability = appendSnippetInputFieldVars({
      isSnippetFlow,
      availableNodes,
      fields: snippetInputFields,
      title: t(($) => $.panelTitle, { ns: 'snippet' }),
    })

    const { parentNode: iterationNode } = getNodeInfo(nodeId, nodes)

    const availableVars = filterSnippetSystemVars(
      [
        ...snippetInputFieldAvailability.availableVars,
        ...getNodeAvailableVars({
          parentNode: iterationNode,
          beforeNodes: availableNodes,
          isChatflow,
          filterVar,
          hideEnv,
          hideChatVar,
        }),
      ],
      isSnippetFlow,
    )
    const result = {
      node,
      availableVars,
      availableNodes: snippetInputFieldAvailability.availableNodes,
    }
    nodeAvailabilityMap[nodeId] = result
  })
  return nodeAvailabilityMap
}

export const useGetNodesAvailableVarList = () => {
  const { t } = useTranslation(['snippet'])
  const snippetInputFields = useSnippetDraftStore((s) => s.inputFields)
  const { getTreeLeafNodes, getBeforeNodesInSameBranchIncludeParent } = useWorkflow()
  const { getNodeAvailableVars } = useWorkflowVariables()
  const isChatflow = useAtomValue(isChatflowAtom)
  const isSnippetFlow = useAtomValue(editorResourceKindAtom) === 'snippet'
  const getNodesAvailableVarList = useCallback(
    (
      nodes: Node[],
      {
        onlyLeafNodeVar,
        filterVar,
        hideEnv,
        hideChatVar,
        passedInAvailableNodes,
        allPluginInfoList,
      }: Params = {
        onlyLeafNodeVar: false,
        filterVar: () => true,
      },
    ) => {
      const nodeAvailabilityMap: {
        [key: string]: { availableVars: NodeOutPutVar[]; availableNodes: Node[] }
      } = {}

      nodes.forEach((node) => {
        const nodeId = node.id
        let availableNodes =
          passedInAvailableNodes ||
          (onlyLeafNodeVar
            ? getTreeLeafNodes(nodeId)
            : getBeforeNodesInSameBranchIncludeParent(nodeId))
        if (node.data.type === BlockEnum.Loop) availableNodes = [...availableNodes, node]
        const snippetInputFieldAvailability = appendSnippetInputFieldVars({
          isSnippetFlow,
          availableNodes,
          fields: snippetInputFields,
          title: t(($) => $.panelTitle, { ns: 'snippet' }),
        })

        const { parentNode: iterationNode } = getNodeInfo(nodeId, nodes)

        const availableVars = filterSnippetSystemVars(
          [
            ...snippetInputFieldAvailability.availableVars,
            ...getNodeAvailableVars({
              parentNode: iterationNode,
              beforeNodes: availableNodes,
              isChatflow,
              filterVar,
              hideEnv,
              hideChatVar,
              allPluginInfoList,
            }),
          ],
          isSnippetFlow,
        )
        const result = {
          node,
          availableVars,
          availableNodes: snippetInputFieldAvailability.availableNodes,
        }
        nodeAvailabilityMap[nodeId] = result
      })
      return nodeAvailabilityMap
    },
    [
      getTreeLeafNodes,
      getBeforeNodesInSameBranchIncludeParent,
      getNodeAvailableVars,
      isChatflow,
      isSnippetFlow,
      snippetInputFields,
      t,
    ],
  )
  return {
    getNodesAvailableVarList,
  }
}

export default useNodesAvailableVarList
