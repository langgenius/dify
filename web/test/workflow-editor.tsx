import type { ReactElement } from 'react'
import { renderWorkflowFlowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { seedModelProviderQueries } from './console/model-provider'
import { consoleQueryKey } from './console/operation-hooks'
import { createConsoleQueryWrapper } from './console/query-data'
import { seedToolProviders } from './console/tool-providers'

/** Real workflow and query providers for editors that resolve workflow variable references. */
export function renderWorkflowEditor(
  ui: ReactElement,
  options: Parameters<typeof renderWorkflowFlowComponent>[1] = {},
) {
  const { queryClient } = createConsoleQueryWrapper({
    appDslVersion: '0.6.0',
  })
  seedModelProviderQueries(queryClient)
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  queryClient.setQueryData(consoleQueryKey('spec.schemaDefinitions.get'), [])
  return renderWorkflowFlowComponent(ui, { queryClient, ...options })
}
