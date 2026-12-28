import { renderWorkflowFlowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { consoleQueryKey } from '@/test/console/operation-hooks'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'

export function renderAssigner(...[ui, options]: Parameters<typeof renderWorkflowFlowComponent>) {
  const { queryClient } = createConsoleQueryWrapper()
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  queryClient.setQueryData(consoleQueryKey('spec.schemaDefinitions.get'), [])
  return renderWorkflowFlowComponent(ui, { queryClient, ...options })
}
