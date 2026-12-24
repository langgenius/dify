import type { AppPartial, CreateAppPayload } from '@dify/contracts/api/console/apps/types.gen'

export type AppType = CreateAppPayload['mode']
export type WorkflowAppMode = Extract<AppType, 'workflow' | 'advanced-chat'>

export const APP_TYPES = [
  'workflow',
  'advanced-chat',
  'chat',
  'agent-chat',
  'completion',
] as const satisfies readonly AppType[]

export function isWorkflowAppMode(mode: string): mode is WorkflowAppMode {
  return mode === 'workflow' || mode === 'advanced-chat'
}

export function supportsAppDeploy(mode: string, enabled: boolean | undefined) {
  return enabled === true && isWorkflowAppMode(mode)
}

export function supportsPublishStatusFilter(category: AppPartial['mode'] | 'all') {
  return category === 'all' || isWorkflowAppMode(category)
}

export function showsAppPublishStatus(
  app: Pick<AppPartial, 'mode' | 'workflow_kind' | 'workflow'>,
) {
  return isWorkflowAppMode(app.mode) && app.workflow_kind !== 'evaluation' && !app.workflow
}
