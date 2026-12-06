import type {
  AppDetailWithSite,
  ConversationWithSummary,
} from '@dify/contracts/api/console/apps/types.gen'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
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
  mode = 'chat',
  timezone = 'UTC',
  isEmailSetup = false,
}: { mode?: AppDetailWithSite['mode']; timezone?: string; isEmailSetup?: boolean } = {}) {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { timezone },
    currentWorkspace: { id: TEST_WORKSPACE_ID, role: 'admin' },
    systemFeatures: { deployment_edition: 'COMMUNITY', is_email_setup: isEmailSetup },
  })
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  const screen = await render(
    <ConsoleProvider>
      <UrlState>
        <Logs appDetail={createAppDetailFixture({ id: appId, mode, name: 'Support Assistant' })} />
      </UrlState>
    </ConsoleProvider>,
  )
  const trigger = screen.getByRole('button', { name: 'appLog.export.title' })
  const dialog = page.getByRole('dialog', { name: 'appLog.export.title' })
  const lastExport = dialog.getByRole('group', { name: 'appLog.export.last' })
  const activeExport = dialog.getByRole('group', { name: 'appLog.export.inProgress' })
  await expect.element(trigger).toBeEnabled()
  return { screen, trigger, dialog, lastExport, activeExport }
}

export function captureLogExportDownloads() {
  const requests: string[] = []
  const recordDownload = (event: MouseEvent) => {
    const href =
      event.target instanceof Element ? event.target.closest('a')?.getAttribute('href') : null
    if (!href?.startsWith('/log-exports/')) return
    event.preventDefault()
    requests.push(href)
  }
  document.addEventListener('click', recordDownload, true)
  onTestFinished(() => document.removeEventListener('click', recordDownload, true))
  return requests
}
