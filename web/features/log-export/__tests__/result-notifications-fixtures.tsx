import type {
  ConversationLogExportLatestTaskResponse,
  ConversationLogExportStatusResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { LogExportResultResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { FakeApi } from '@/test/fake-api'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  appId,
  sampleConversation,
  taskId,
} from '@/app/components/app/log/__tests__/log-export-fixtures'
import { createErrorToastCaches } from '@/app/query-error-toast'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import requestErrors from '@/i18n/locales/en-US/request-errors.json'
import time from '@/i18n/locales/en-US/time.json'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { createTestNavigation } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { LOG_EXPORT_RESULTS_CHANGED } from '../result-state'
import { ConsolePage } from './result-notifications-test-page'
import { logExportAccountId, mockLogExportDownloadUrlResponse } from './test-helpers'

export const retryId = '4a89d5a0-6223-4ef6-b388-09f8d38d0e41'
export const createResult = (
  overrides: Partial<LogExportResultResponse> = {},
): LogExportResultResponse => ({
  kind: 'conversation',
  app_id: appId,
  app_name: 'Support Assistant',
  task_id: taskId,
  status: 'ready',
  start: '2026-12-01T00:00:00Z',
  end: '2026-12-07T23:59:59Z',
  expires_at: new Date(Date.now() + 60 * 60 * 1000).toISOString(),
  ...overrides,
})

type Scope = { workspace_id: string; account_id: string }
export const currentScope = { workspace_id: TEST_WORKSPACE_ID, account_id: logExportAccountId }
export const scopeKey = (scope: Scope) => `${scope.workspace_id}:${scope.account_id}`

export function createResultNotificationFixture() {
  const resultsByScope = new Map<string, LogExportResultResponse[]>()
  const resultPage = (scope: Scope) => resultsByScope.get(scopeKey(scope)) ?? []
  let latest: ConversationLogExportLatestTaskResponse | null = null
  let status: ConversationLogExportStatusResponse['status'] = 'pending'
  let hasActive = false
  const api = {
    console: {
      notification: {
        get: () => ({ should_show: false, notifications: [] }),
        dismiss: { post: () => ({ result: 'success' }) },
      },
      workspaces: {
        current: {
          logExports: {
            results: {
              get: ({ query }) => ({
                results: resultPage(query),
                next_offset: null,
                has_active: scopeKey(query) === scopeKey(currentScope) && hasActive,
              }),
              byExportKind: {
                byTargetId: {
                  byTaskId: {
                    delete: ({ params, query }) => {
                      resultsByScope.set(
                        scopeKey(query),
                        resultPage(query).filter((result) => result.task_id !== params.task_id),
                      )
                    },
                    post: ({ params, query }) => {
                      resultsByScope.set(
                        scopeKey(query),
                        resultPage(query).filter((result) => result.task_id !== params.task_id),
                      )
                      status = 'pending'
                      hasActive = true
                      return { task_id: retryId, status }
                    },
                  },
                },
              },
            },
          },
        },
      },
      apps: {
        byAppId: {
          annotations: { count: { get: () => ({ count: 0 }) } },
          chatConversations: {
            get: () => ({
              data: [sampleConversation],
              total: 1,
              page: 1,
              limit: 10,
              has_more: false,
            }),
            identityOptions: { get: () => ({ data: [] }) },
          },
          conversationLogExports: {
            latest: { get: () => ({ task: latest }) },
            preview: { get: () => ({ counts: { conversation_count: 1, message_count: 2 } }) },
            post: ({ body }) => {
              status = 'pending'
              hasActive = true
              latest = {
                task_id: taskId,
                status,
                estimated_rows: body.estimated_rows,
                filters: {
                  keyword: null,
                  start: null,
                  end: null,
                  annotation_status: body.annotation_status ?? 'all',
                  sort_by: body.sort_by ?? '-created_at',
                  end_user_ids: body.end_user_ids ?? [],
                  account_ids: body.account_ids ?? [],
                },
              }
              return { task_id: taskId, status, estimated_rows: body.estimated_rows }
            },
            byTaskId: {
              get: ({ params }) => ({ task_id: params.task_id, status, estimated_rows: 2 }),
              downloadUrl: {
                post: ({ params }) =>
                  mockLogExportDownloadUrlResponse('conversation', params.app_id, params.task_id),
              },
              cancel: {
                post: ({ params }) => {
                  status = 'canceled'
                  hasActive = false
                  return { task_id: params.task_id, status }
                },
              },
            },
          },
          workflowLogExports: {
            byTaskId: {
              downloadUrl: {
                post: ({ params }) =>
                  mockLogExportDownloadUrlResponse('workflow', params.app_id, params.task_id),
              },
            },
          },
        },
      },
      agent: {
        byAgentId: {
          logExports: {
            byTaskId: {
              downloadUrl: {
                post: ({ params }) =>
                  mockLogExportDownloadUrlResponse('agent', params.agent_id, params.task_id),
              },
            },
          },
        },
      },
    },
  } satisfies FakeApi

  function finish(taskStatus: 'ready' | 'failed', id = taskId) {
    status = taskStatus
    hasActive = false
    if (latest) latest = { ...latest, status }
    resultsByScope.set(scopeKey(currentScope), [createResult({ task_id: id, status })])
  }

  return { api, resultsByScope, resultPage, finish }
}

export const notificationsRegion = () => page.getByRole('region', { name: 'Notifications' })
export const readyToast = () =>
  notificationsRegion().getByRole('dialog', { name: 'Your log export is ready' })
export const failedToast = () =>
  notificationsRegion().getByRole('dialog', { name: 'Log export failed' })
export const dialog = () => page.getByRole('dialog', { name: 'Export logs' })

export async function renderConsole(
  withLogs = false,
  edition: 'CLOUD' | 'COMMUNITY' = 'COMMUNITY',
) {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { appLog, common, requestErrors, time } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const invalidation = createMutationInvalidation()
  const { wrapper: ConsoleProvider, queryClient } = createConsoleQueryWrapper({
    queryClient: createConsoleQueryClient({
      caches: createErrorToastCaches({ onMutationSuccess: invalidation.onMutationSuccess }),
      invalidation,
    }),
    accountProfile: { id: logExportAccountId, timezone: 'UTC' },
    currentWorkspace: { id: TEST_WORKSPACE_ID, role: 'admin' },
    systemFeatures: { deployment_edition: edition, is_email_setup: false },
    ...(edition === 'CLOUD' && {
      features: { billing: { subscription: { plan: 'professional' } } },
    }),
  })
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  const { NavigationProvider } = createTestNavigation({ url: '/apps' })
  const screen = await render(
    <NavigationProvider>
      <ConsoleProvider>
        <UrlState>
          <I18nextProvider i18n={i18n}>
            <ConsolePage withLogs={withLogs} />
          </I18nextProvider>
        </UrlState>
      </ConsoleProvider>
    </NavigationProvider>,
  )
  return { screen, queryClient }
}

export function announceOtherTab() {
  const channel = new BroadcastChannel(LOG_EXPORT_RESULTS_CHANGED)
  channel.postMessage(null)
  channel.close()
}
