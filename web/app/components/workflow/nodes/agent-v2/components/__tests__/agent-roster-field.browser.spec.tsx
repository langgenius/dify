import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { Suspense, use, useRef, useState } from 'react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createAgentFixture } from '@/test/fixtures/agent'
import { render } from '@/test/render-with-router'
import { AgentRosterDetailDialogContent } from '../agent-roster-detail-dialog'
import { AgentRosterField } from '../agent-roster-field'

it('keeps Agent settings and detail dialog controls visible while content loads and returns focus on close', async () => {
  const { promise, resolve } = createDeferred<string>()
  const { wrapper: QueryProvider } = createConsoleQueryWrapper()
  const agent = createAgentFixture({ id: 'roster-agent', name: 'Roster Agent' })

  function Details() {
    return <p>{use(promise)}</p>
  }

  function Settings() {
    const portalContainerRef = useRef<HTMLDivElement>(null)
    const [detailHandle] = useState(() => createDialogHandle())

    return (
      <div ref={portalContainerRef}>
        <p>Agent task</p>
        <AgentRosterField agent={agent} panelHandle={detailHandle} onChange={() => {}} />
        <Dialog handle={detailHandle} modal={false} disablePointerDismissal>
          <AgentRosterDetailDialogContent agent={agent} container={portalContainerRef}>
            <Details />
          </AgentRosterDetailDialogContent>
        </Dialog>
      </div>
    )
  }

  const screen = await render(
    <QueryProvider>
      <Suspense fallback={<p>Loading Agent settings</p>}>
        <Settings />
      </Suspense>
    </QueryProvider>,
  )

  const trigger = screen.getByRole('button', {
    name: /^workflowAgent\.nodes\.agent\.roster\.openPanel/,
  })
  await trigger.click()
  const dialog = screen.getByRole('dialog', { name: 'Roster Agent' })
  const closeButton = dialog.getByRole('button', { name: 'common.operation.close' })
  await expect.element(closeButton).toBeVisible()
  await expect.element(dialog.getByRole('progressbar', { name: 'common.loading' })).toBeVisible()
  await expect.element(screen.getByText('Agent task')).toBeVisible()

  resolve('Agent details')
  await expect.element(dialog.getByText('Agent details')).toBeVisible()

  await closeButton.click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})
