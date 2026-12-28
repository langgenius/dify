import type { TFunction } from 'i18next'
import type { ValueSelector } from '@/app/components/workflow/types'

// Keep task markers and exclusions aligned with core/agent/workflow_references.py.
// Routes use a separate template parser. Query and files arrive through the run context.
const taskMarker = /\{\{#([^{}#]+)#\}\}/g
const reservedTaskNamespaces = new Set([
  'sys',
  'env',
  'conversation',
  'rag',
  'current',
  'last_run',
  'error_message',
  '$output',
])

export function getAgentTaskSelectors(task: string | undefined) {
  return Array.from((task ?? '').matchAll(taskMarker), ([, path]) =>
    path!
      .split('.')
      .map((part) => part.trim())
      .filter(Boolean),
  ).filter((selector) => selector.length > 1)
}

export function isAgentTaskOutput([namespace = '']: ValueSelector) {
  return !reservedTaskNamespaces.has(namespace)
}

export function getAgentTaskVariableError(task: string | undefined, t: TFunction<['workflow']>) {
  const unsupported = new Set(
    getAgentTaskSelectors(task)
      .filter((selector) => !isAgentTaskOutput(selector))
      .map((selector) => selector.join('.')),
  )
  if (!unsupported.size) return
  return t(($) => $['nodes.agent.task.unsupportedVariables'], {
    ns: 'workflow',
    variables: [...unsupported].join(', '),
  })
}
