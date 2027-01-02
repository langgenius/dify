import type { ReactElement } from 'react'
import type { WorkflowProviderOptions } from './workflow-test-providers'
import { ReactFlowProvider } from 'reactflow'
import { render } from 'vitest-browser-react'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { consoleQueryKey } from '@/test/console/operation-hooks'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { fullWorkflowAccessControl } from '../hooks-store/store'
import { createStoresFromOptions, createWorkflowWrapper } from './workflow-test-providers'

// Browser fixtures own their geometry, interactions and network guards explicitly.
export async function renderWorkflowBrowserComponent(
  ui: ReactElement,
  options: WorkflowProviderOptions = {},
) {
  const { queryClient: defaultClient } = createConsoleQueryWrapper({
    appDslVersion: '0.6.0',
  })
  const queryClient = options.queryClient ?? defaultClient
  seedModelProviderQueries(queryClient)
  queryClient.setQueryData(consoleQueryKey('workspaces.current.triggers.get', {}), [])
  queryClient.setQueryData(consoleQueryKey('rag.pipelines.recommendedPlugins.get'), {
    installed_recommended_plugins: [],
    uninstalled_recommended_plugins: [],
  })
  queryClient.setQueryData(consoleQueryKey('spec.schemaDefinitions.get'), [])
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  const stores = createStoresFromOptions({
    ...options,
    hooksStoreProps: {
      accessControl: fullWorkflowAccessControl,
      doSyncWorkflowDraft: async () => undefined,
      ...options.hooksStoreProps,
    },
  })
  const Wrapper = createWorkflowWrapper(stores, options.historyStore, queryClient, options.resource)
  const screen = await render(
    <Wrapper>
      <ReactFlowProvider>{ui}</ReactFlowProvider>
    </Wrapper>,
  )
  return { ...screen, ...stores }
}
