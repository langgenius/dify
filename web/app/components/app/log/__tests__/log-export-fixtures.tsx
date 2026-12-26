import type {
  AppDetailWithSite,
  ConversationWithSummary,
} from '@dify/contracts/api/console/apps/types.gen'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { AppToaster } from '@/app/notifications/app-toaster'
import LogDeletionNotifications from '@/features/log-deletion/result-notifications'
import { logExportAccountId } from '@/features/log-export/__tests__/test-helpers'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import Logs from '../index'

export const appId = '9c3a7d1e-26e4-4c36-8d49-5e27f8c3a901'
export const taskId = '4a89d5a0-6223-4ef6-b388-09f8d38d0e40'
export const endUserId = 'e0c627f9-78d3-4dce-86a0-a19e245f465b'

export const sampleConversation: ConversationWithSummary = {
  id: 'conversation-1',
  name: 'How do I get a refund?',
  summary: 'How do I get a refund?',
  from_end_user_id: endUserId,
  from_end_user_session_id: 'user-1024',
  from_source: 'api',
  annotated: false,
  status: 'normal',
  message_count: 2,
  created_at: 1794951000,
  updated_at: 1794951120,
}

export async function renderConversationLogExport({
  role = 'admin',
  mode = 'chat',
  timezone = 'UTC',
  isEmailSetup = false,
}: {
  role?: 'owner' | 'admin'
  mode?: AppDetailWithSite['mode']
  timezone?: string
  isEmailSetup?: boolean
} = {}) {
  const { wrapper: ConsoleProvider, queryClient } = createConsoleQueryWrapper({
    accountProfile: { id: logExportAccountId, timezone },
    currentWorkspace: { id: TEST_WORKSPACE_ID, role },
    systemFeatures: { deployment_edition: 'COMMUNITY', is_email_setup: isEmailSetup },
  })
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  const logs = (name: string) => (
    <ConsoleProvider>
      {role === 'owner' && (
        <>
          <AppToaster timeout={5000} limit={3} />
          <LogDeletionNotifications />
        </>
      )}
      <UrlState>
        <Logs appDetail={createAppDetailFixture({ id: appId, mode, name })} />
      </UrlState>
    </ConsoleProvider>
  )
  const screen = await render(logs('Support Assistant'))
  const renameApp = (name: string) => screen.rerender(logs(name))
  const name = role === 'owner' ? 'appLog.management.title' : 'appLog.export.title'
  const trigger = screen.getByRole('button', { name })
  const dialog = page.getByRole('dialog', { name })
  const lastExport = dialog.getByRole('group', { name: 'appLog.export.last' })
  const activeExport = dialog.getByRole('group', { name: 'appLog.export.inProgress' })
  await expect.element(trigger).toBeEnabled()
  return { screen, trigger, dialog, lastExport, activeExport, queryClient, renameApp }
}
