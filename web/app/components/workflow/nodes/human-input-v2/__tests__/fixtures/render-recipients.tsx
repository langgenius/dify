import type { HumanInputV2Recipient } from '../../types'
import { QueryClientProvider } from '@tanstack/react-query'
import { createStore, Provider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { ReactFlowProvider } from 'reactflow'
import { render } from 'vitest-browser-react'
import { seedSystemFeatures } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { createTestQueryClient } from '@/test/query-client'
import { EditorResourceScope } from '../../../../editor-resource/provider'
import { HooksStoreContextProvider } from '../../../../hooks-store/provider'
import { createWorkflowStore, WorkflowContext } from '../../../../store/workflow'
import { contact, contactApi } from './contact-api'
import { RecipientsHarness } from './recipients-harness'

export async function renderRecipients(
  initial: HumanInputV2Recipient[] = [{ type: 'contact', contact_id: contact.id }],
) {
  onTestFinished(
    installFakeApi({
      console: {
        features: { get: () => contactApi.features() },
        spec: { schemaDefinitions: { get: () => [] } },
        workspaces: {
          current: {
            tools: {
              builtin: { get: () => [] },
              api: { get: () => [] },
              workflow: { get: () => [] },
              mcp: { get: () => [] },
            },
            summary: {
              get: () => ({
                id: 'workspace-1',
                name: 'QA workspace',
                role: 'editor',
                plan: null,
                credits: null,
                max_active_requests: 0,
              }),
            },
            humanInput: {
              v2: {
                contacts: { get: () => contactApi.contacts() },
                memberContacts: { count: { get: () => contactApi.memberContactCount() } },
                contactOptions: {
                  get: (input) => contactApi.options({ query: input?.query ?? {} }),
                  batch: { get: (input) => contactApi.batch(input) },
                },
              },
            },
          },
        },
      },
    }),
  )
  const client = createTestQueryClient()
  seedSystemFeatures(client)
  const store = createStore()
  store.set(queryClientAtom, client)
  const observe = vi.fn()
  await render(
    <Provider store={store}>
      <QueryClientProvider client={client}>
        <ReactFlowProvider>
          <WorkflowContext value={createWorkflowStore({})}>
            <HooksStoreContextProvider>
              <EditorResourceScope
                resource={{
                  kind: 'app',
                  collaborationEnabled: false,
                  appId: 'app-1',
                  mode: 'workflow',
                }}
              >
                <RecipientsHarness initial={initial} observe={observe} />
              </EditorResourceScope>
            </HooksStoreContextProvider>
          </WorkflowContext>
        </ReactFlowProvider>
      </QueryClientProvider>
    </Provider>,
  )
  return { client, observe }
}
