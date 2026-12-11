import type {
  AppDetailWithSite,
  WorkflowResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { InputVar, Node } from '@/app/components/workflow/types'
import type { DocPathWithoutLang } from '@/types/doc-paths'
import { BlockEnum, isTriggerNode } from '@/app/components/workflow/types'
import { getWebAppRouteSegment } from '@/service/webapp-address'
import { basePath } from '@/utils/var'

export type PublishedWorkflow = WorkflowResponse | null | undefined

const EMPTY_WORKFLOW_NODES: Node[] = []

const APP_API_REFERENCE_PATHS: Partial<Record<AppDetailWithSite['mode'], DocPathWithoutLang>> = {
  'advanced-chat': '/api-reference/guides/chatflow',
  'agent-chat': '/api-reference/guides/chat',
  chat: '/api-reference/guides/chat',
  completion: '/api-reference/guides/completion',
  workflow: '/api-reference/guides/workflow',
}

export function getAppApiReferencePath(appMode: AppDetailWithSite['mode']) {
  return APP_API_REFERENCE_PATHS[appMode]
}

const SUPPORTED_LOG_DELETION_APP_MODES = new Set<string>([
  'completion',
  'chat',
  'agent-chat',
  'advanced-chat',
  'workflow',
  'agent',
])

export function supportsApiLogDeletion(appMode: string | undefined): boolean {
  return Boolean(appMode && SUPPORTED_LOG_DELETION_APP_MODES.has(appMode))
}

export function getPublishedWorkflowState(appInfo: AppDetailWithSite, workflow: PublishedWorkflow) {
  const isWorkflowApp = appInfo.mode === 'workflow'
  const requiresPublishedWorkflow = isAdvancedApp(appInfo)
  const nodes = getPublishedWorkflowNodes(workflow)
  const hasStartNode = nodes.some((node) => node.data.type === BlockEnum.Start)
  const hasTriggerNode = isWorkflowApp && nodes.some((node) => isTriggerNode(node.data.type))

  return {
    hasStartNode,
    hasTriggerNode,
    isUnpublished: requiresPublishedWorkflow && !workflow?.graph,
    isWorkflowApp,
    requiresPublishedWorkflow,
  }
}

export function getPublishedWorkflowNodes(workflow: PublishedWorkflow) {
  return Array.isArray(workflow?.graph?.nodes)
    ? (workflow.graph.nodes as Node[])
    : EMPTY_WORKFLOW_NODES
}

export function getBuiltInAccessUrls(appInfo: AppDetailWithSite) {
  return {
    api: appInfo.api_base_url ?? '',
    webApp: appInfo.site?.access_token
      ? `${appInfo.site.app_base_url}${basePath}/${getWebAppRouteSegment(appInfo.mode)}/${appInfo.site.access_token}`
      : '',
  }
}

export function getHiddenStartInputs(workflow: PublishedWorkflow) {
  const startNode = getPublishedWorkflowNodes(workflow).find(
    (node) => node.data.type === BlockEnum.Start,
  )

  return ((startNode?.data as { variables?: InputVar[] } | undefined)?.variables ?? []).filter(
    (variable) => variable.hide === true,
  )
}

export function isAdvancedApp(appInfo: AppDetailWithSite) {
  return appInfo.mode === 'workflow' || appInfo.mode === 'advanced-chat'
}
