import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { screen, waitForElementToBeRemoved, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useRef, useState } from 'react'
import { AgentPreviewHeader } from '@/features/agent-v2/agent-editor/preview/header'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { createAgentFixture } from '@/test/fixtures/agent'
import { AgentRosterDetailDialogContent } from '../agent-roster-detail-dialog'
import { AgentRosterField } from '../agent-roster-field'
import { InlineAgentConfigureDialogContent } from '../inline-agent-configure-dialog'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

function renderDetailRoster(permissionKeys = ['agent.acl.edit'], role = 'Shared roster agent') {
  const onMakeCopy = vi.fn()
  const agent = createAgentFixture({
    id: 'roster-agent-1',
    name: 'Roster Agent',
    permission_keys: permissionKeys,
    role,
    description: 'Agent description',
  })

  function Harness() {
    const portalContainerRef = useRef<HTMLDivElement>(null)
    const [detailHandle] = useState(() => createDialogHandle())

    return (
      <div ref={portalContainerRef}>
        <AgentRosterField agent={agent} panelHandle={detailHandle} onChange={vi.fn()} />
        <Dialog handle={detailHandle} modal={false} disablePointerDismissal>
          <AgentRosterDetailDialogContent
            agent={agent}
            container={portalContainerRef}
            onMakeCopy={onMakeCopy}
          />
        </Dialog>
      </div>
    )
  }

  render(<Harness />)
  return { onMakeCopy }
}

describe('AgentRosterField and agent surfaces', () => {
  it('keeps inline mode controls independent from the roster field label and identity', async () => {
    const user = userEvent.setup()
    function Harness() {
      const [inlineHandle] = useState(() => createDialogHandle())
      return (
        <>
          <AgentRosterField isInlineSetup panelHandle={inlineHandle} onChange={vi.fn()} />
          <Dialog handle={inlineHandle} disablePointerDismissal>
            <InlineAgentConfigureDialogContent agentName="Inline Agent">
              <AgentPreviewHeader
                mode="build"
                previewEnabled
                onModeChange={vi.fn()}
                onOpenWorkingDirectory={vi.fn()}
                onRefresh={vi.fn()}
              />
            </InlineAgentConfigureDialogContent>
          </Dialog>
        </>
      )
    }

    render(<Harness />)
    await user.click(
      screen.getByRole('button', {
        name: /^workflowAgent\.nodes\.agent\.roster\.openPanel/,
      }),
    )
    const dialog = within(await screen.findByRole('dialog', { name: 'Inline Agent' }))
    const modes = within(
      dialog.getByRole('radiogroup', {
        name: 'agentV2.agentDetail.configure.rightPanel.modeLabel',
      }),
    )
    const build = modes.getByRole('radio', {
      name: 'agentV2.agentDetail.configure.rightPanel.build',
    })
    const preview = modes.getByRole('radio', {
      name: 'agentV2.agentDetail.configure.rightPanel.preview',
    })
    expect(build.id).not.toBe(preview.id)
  })

  it('keeps the inline dialog close control available before its workspace loads', async () => {
    const user = userEvent.setup()
    function Harness() {
      const [inlineHandle] = useState(() => createDialogHandle())
      return (
        <>
          <AgentRosterField isInlineSetup panelHandle={inlineHandle} onChange={vi.fn()} />
          <Dialog handle={inlineHandle} disablePointerDismissal>
            <InlineAgentConfigureDialogContent agentName="Inline Agent" />
          </Dialog>
        </>
      )
    }

    render(<Harness />)
    await user.click(
      screen.getByRole('button', { name: /^workflowAgent\.nodes\.agent\.roster\.openPanel/ }),
    )
    const dialog = await screen.findByRole('dialog', { name: 'Inline Agent' })
    const closed = waitForElementToBeRemoved(dialog)
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.close' }))
    await closed
    expect(dialog).not.toBeInTheDocument()
  })

  it('copies the roster agent from its detail panel', async () => {
    const user = userEvent.setup()
    const { onMakeCopy } = renderDetailRoster()

    await user.click(
      screen.getByRole('button', { name: /^workflowAgent\.nodes\.agent\.roster\.openPanel/ }),
    )

    await user.click(
      await screen.findByRole('button', { name: 'workflowAgent.nodes.agent.roster.makeCopy' }),
    )
    expect(onMakeCopy).toHaveBeenCalledTimes(1)
    expect(
      screen.getByRole('link', { name: 'workflowAgent.nodes.agent.roster.editInConsole' }),
    ).toHaveAttribute('href', expect.stringContaining('roster-agent-1'))
  })

  it('does not substitute the agent description for an empty role', async () => {
    const user = userEvent.setup()
    renderDetailRoster(['agent.acl.edit'], '')
    expect(screen.queryByText('Agent description')).not.toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: /^workflowAgent\.nodes\.agent\.roster\.openPanel/ }),
    )
    expect(screen.queryByText('Agent description')).not.toBeInTheDocument()
  })

  it('does not offer editing for a preview-only Agent', async () => {
    const user = userEvent.setup()
    renderDetailRoster(['agent.acl.preview'])

    await user.click(
      screen.getByRole('button', { name: /^workflowAgent\.nodes\.agent\.roster\.openPanel/ }),
    )

    expect(
      screen.queryByRole('link', { name: 'workflowAgent.nodes.agent.roster.editInConsole' }),
    ).not.toBeInTheDocument()
  })
})
