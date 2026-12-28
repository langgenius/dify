import type { CallLogSummary } from '@dify/contracts/api/console/apps/types.gen'
import type { ComponentProps, PropsWithChildren, ReactNode } from 'react'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import runLog from '@/i18n/locales/en-US/run-log.json'
import share from '@/i18n/locales/en-US/share.json'
import workflowLogic from '@/i18n/locales/en-US/workflow-logic.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import agentV2Ja from '@/i18n/locales/ja-JP/agent-v-2.json'
import agentV2Zh from '@/i18n/locales/zh-Hans/agent-v-2.json'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { downloadBlob } from '@/utils/download'
import TracingPanel from '../tracing-panel'
import {
  analyst,
  failedCall,
  inventory,
  inventoryCall,
  nodeExecutionId,
  retainedPreviewCall,
  successfulCall,
  workflowRunId,
} from './subagent-calls.fixtures'

const fileEndpoint = (contents: string) => ({
  files: {
    byFileId: { get: () => new Blob([contents], { type: 'application/octet-stream' }) },
  },
})

export function setupSubagentCallsApi() {
  return setupFakeApi({
    console: {
      agent: {
        byAgentId: {
          get: ({ params }) => (params.agent_id === inventory.id ? inventory : analyst),
          logs: {
            agentCalls: {
              bySourceCallId: {
                children: { byCallId: fileEndpoint('Warehouse A,120') },
                get: ({ params, query }) => {
                  if (params.source_call_id === inventoryCall.call_id)
                    return { page: { items: [] } }
                  return query?.call_id
                    ? { detail: inventoryCall }
                    : { page: { items: [inventoryCall] } }
                },
              },
            },
          },
        },
      },
      apps: {
        byAppId: {
          workflows: {
            draft: {
              nodes: {
                byNodeId: {
                  lastRun: {
                    byNodeExecutionId: {
                      agentCalls: {
                        byCallId: fileEndpoint('Stock,120'),
                        get: ({ query }) =>
                          query?.call_id
                            ? { detail: retainedPreviewCall }
                            : { page: { items: [retainedPreviewCall] } },
                      },
                    },
                  },
                },
              },
            },
          },
          workflowAppLogs: {
            byWorkflowRunId: {
              agentCalls: { byCallId: fileEndpoint('Supplier A,Thursday') },
              agentCallNodeExecutions: {
                get: () => ({
                  data: [
                    { node_execution_id: nodeExecutionId, node_id: 'agent-node', title: 'Agent' },
                  ],
                }),
              },
              nodeExecutions: {
                byNodeExecutionId: {
                  agentCalls: {
                    get: ({ query }) => {
                      if (query?.call_id === failedCall.call_id) return { detail: failedCall }
                      if (query?.call_id === successfulCall.call_id)
                        return { detail: successfulCall }
                      return {
                        page: { items: [successfulCall, failedCall] satisfies CallLogSummary[] },
                      }
                    },
                  },
                },
              },
            },
          },
        },
      },
    },
  })
}

export function renderTracing(props: ComponentProps<typeof TracingPanel>, language = 'en-US') {
  return renderWithProviders(<TracingPanel {...props} />, language)
}

export async function renderWithProviders(ui: ReactNode, language = 'en-US') {
  await page.viewport(1000, 800)
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const i18n = createInstance()
  await i18n.init({
    lng: language,
    fallbackLng: 'en-US',
    keySeparator: false,
    resources: {
      'ja-JP': { agentV2: agentV2Ja },
      'zh-Hans': { agentV2: agentV2Zh },
      'en-US': {
        agentRoster,
        agentV2,
        appLog,
        common,
        runLog,
        share,
        workflow,
        workflowLogic,
      },
    },
  })

  function Wrapper({ children }: PropsWithChildren) {
    return (
      <I18nextProvider i18n={i18n}>
        <Providers>{children}</Providers>
      </I18nextProvider>
    )
  }

  return Object.assign(await render(ui, { wrapper: Wrapper }), { queryClient })
}

export function renderPublishedAgent(language = 'en-US') {
  return renderTracing(
    {
      workflowLogRun: { appId: TEST_APP_ID, workflowRunId },
      list: [
        createNodeTracing({
          id: nodeExecutionId,
          node_id: 'agent-node',
          node_type: BlockEnum.Agent,
          title: 'Research agent',
          status: NodeRunningStatus.Succeeded,
        }),
      ],
    },
    language,
  )
}

export async function expectDownload(fileName: string, contents: string) {
  await page.getByRole('button', { name: `Download ${fileName}` }).click()
  await expect
    .poll(() => downloadBlob)
    .toHaveBeenCalledExactlyOnceWith({
      data: expect.any(Blob),
      fileName,
    })
  expect(await vi.mocked(downloadBlob).mock.calls[0]![0].data.text()).toBe(contents)
}
