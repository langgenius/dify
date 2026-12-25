import type { ConversationWithSummary } from '@dify/contracts/api/console/apps/types.gen'
import { render } from 'vitest-browser-react'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper, seedAppDetail } from '@/test/console/query-data'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import LogAnnotation from '../../log-annotation'

export const createConversation = (index: number): ConversationWithSummary => ({
  id: `c4140807-dab7-4184-8945-1059af4c03${String(index).padStart(2, '0')}`,
  name: `Conversation ${index + 1}`,
  summary: 'How do I get a refund?',
  from_end_user_id: 'e0c627f9-78d3-4dce-86a0-a19e245f465b',
  from_end_user_session_id: 'user-1024',
  from_source: 'api',
  annotated: false,
  status: 'normal',
  message_count: 2,
  created_at: 1794951000,
  updated_at: 1794951120,
})

export const conversations = Array.from({ length: 10 }, (_, index) => createConversation(index))

export const logListHandlers = {
  annotations: { count: { get: () => ({ count: 0 }) } },
  chatConversations: {
    get: () => ({
      data: conversations,
      total: 11,
      page: 1,
      limit: 10,
      has_more: true,
    }),
    identityOptions: { get: () => ({ data: [] }) },
  },
}

export function renderLogs(
  appId: string,
  mode: 'advanced-chat' | 'completion' | 'workflow' = 'advanced-chat',
) {
  const { queryClient, wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { timezone: 'UTC' },
    currentWorkspace: { id: TEST_WORKSPACE_ID, role: 'admin' },
    systemFeatures: { deployment_edition: 'COMMUNITY' },
  })
  seedAppDetail(queryClient, createAppDetailFixture({ id: appId, mode, name: 'Support Assistant' }))
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  return render(
    <ConsoleProvider>
      <UrlState>
        <div className="h-dvh overflow-hidden">
          <LogAnnotation appId={appId} pageType="log" />
        </div>
      </UrlState>
    </ConsoleProvider>,
  )
}
