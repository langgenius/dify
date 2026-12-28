import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { AgentCallFiles } from '../agent-call-files'

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        workflowAppLogs: {
          byWorkflowRunId: {
            agentCalls: { byCallId: { files: { byFileId: { get: () => new Blob() } } } },
          },
        },
      },
    },
  },
})

it('keeps focus on the pending file action and allows a keyboard retry after failure', async () => {
  const runId = '019a0000-0000-7000-8000-000000000002'
  const callId = '019a0000-0000-7000-8000-000000000003'
  const fileId = '019a0000-0000-7000-8000-000000000004'
  const { queryClient, wrapper } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  await render(
    <AgentCallFiles
      files={[
        {
          name: 'chart.png',
          reference: 'chart',
          mime_type: 'image/png',
          size: 68,
          availability: 'available',
          download_url: `/console/api/apps/${TEST_APP_ID}/workflow-app-logs/${runId}/agent-calls/${callId}/files/${fileId}`,
        },
      ]}
    />,
    { wrapper },
  )
  await page.getByRole('button', { name: 'appLog.runDetail.fileListDetail' }).click()
  const preview = page.getByRole('button', { name: 'common.operation.view chart.png' })
  const download = page.getByRole('button', { name: 'common.operation.download chart.png' })
  const load =
    fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCalls.byCallId.files.byFileId.get
  for (const [action, other] of [
    [preview, download],
    [download, preview],
  ] as const) {
    await userEvent.tab()
    await expect.element(action).toHaveFocus()
    const pending = hold(load)
    await userEvent.keyboard('{Enter}')
    await pending.arrived
    await expect.element(action).toHaveAttribute('aria-busy', 'true')
    await expect.element(other).toBeDisabled()
    await expect.element(action).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    pending.reject(apiError({ status: 403, message: 'Unavailable' }))
    await expect.element(other).toBeEnabled()
    await expect.element(action).toBeEnabled()
    await expect.element(action).toHaveFocus()
  }
  expect(load).toHaveBeenCalledTimes(2)

  const retry = hold(load)
  await userEvent.keyboard('{Enter}')
  await retry.arrived
  retry.reject(apiError({ status: 403, message: 'Unavailable' }))
  await expect.element(download).toBeEnabled()
  await expect.element(download).toHaveFocus()
  expect(load).toHaveBeenCalledTimes(3)
})
