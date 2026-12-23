import type { IChatItem } from '@/app/components/base/chat/chat/type'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import Log from '@/app/components/base/chat/chat/log'
import { createWorkflowStore, WorkflowContext } from '@/app/components/workflow/store/workflow'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import MessageLogModal from '../message-log-modal'

const runId = '019a0000-0000-7000-8000-000000000002'
const reply: IChatItem = {
  id: 'preview-message',
  content: 'Preview reply',
  isAnswer: true,
  workflow_run_id: runId,
}

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        workflowRuns: {
          byRunId: {
            get: () => ({
              id: runId,
              graph: { nodes: [], edges: [] },
              inputs: { query: 'Preview question' },
              outputs: { answer: reply.content },
              status: 'succeeded',
              created_by_role: 'account',
              created_by_account: {
                id: 'preview-account',
                name: 'Preview executor',
                email: 'preview@example.com',
              },
            }),
            nodeExecutions: { get: () => ({ data: [] }) },
          },
        },
        traceRuns: {
          bySourceKind: {
            bySourceId: {
              get: () => ({
                source_id: runId,
                source_kind: 'workflow',
                status: 'not_collected',
              }),
            },
          },
        },
      },
    },
  },
})

function WorkflowPreview() {
  const [hasOpenedLog, setHasOpenedLog] = useState(false)
  const [selectedLog, setSelectedLog] = useState<IChatItem>()

  return (
    <div className="flex gap-4">
      <section aria-label="Workflow log panel" className="relative">
        {hasOpenedLog && (
          <MessageLogModal
            appId={TEST_APP_ID}
            source="preview"
            currentLogItem={selectedLog}
            fixedWidth
            open={Boolean(selectedLog)}
            onCancel={() => setSelectedLog(undefined)}
            width={400}
          />
        )}
      </section>
      <section aria-label="Workflow preview">
        <p>{reply.content}</p>
        <Log
          logItem={reply}
          onOpenLog={(item) => {
            setSelectedLog(item)
            setHasOpenedLog(true)
          }}
        />
      </section>
    </div>
  )
}

it('opens and reopens the reply log inside the workflow panel', async () => {
  await page.viewport(1200, 800)
  const { wrapper } = createConsoleQueryWrapper()
  const screen = await render(
    <WorkflowContext value={createWorkflowStore({})}>
      <WorkflowPreview />
    </WorkflowContext>,
    { wrapper },
  )
  const preview = screen.getByRole('region', { name: 'Workflow preview' })
  const logButton = preview.getByRole('button', { name: 'common.operation.log' })
  const logPanel = screen.getByRole('region', { name: 'Workflow log panel' })
  const dialog = logPanel.getByRole('dialog', { name: 'appLog.runDetail.title' })

  await logButton.click()
  await expect.element(dialog.getByText('Preview executor')).toBeVisible()
  expect(fake.console.apps.byAppId.workflowRuns.byRunId.get).toHaveBeenCalledWith({
    params: { app_id: TEST_APP_ID, run_id: runId },
  })
  await dialog.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(dialog).not.toBeInTheDocument()

  await logButton.click()
  await expect.element(dialog.getByText('Preview executor')).toBeVisible()
  await dialog.getByRole('heading', { name: 'appLog.runDetail.title' }).click()
  await expect.element(dialog).toBeVisible()
  await preview.getByText(reply.content).click()
  await expect.element(dialog).not.toBeInTheDocument()
})
