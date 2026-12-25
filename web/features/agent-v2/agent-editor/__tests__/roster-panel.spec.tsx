import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { AgentRosterConfigurationPanel } from '../roster-panel'

const getComposer = vi.hoisted(() => vi.fn())
const getWorkflowComposer = vi.hoisted(() => vi.fn())
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.byAgentId.composer.get': getComposer,
      'apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get': getWorkflowComposer,
      'workspaces.current.defaultModel.get': () => ({ data: null }),
    }),
  }
})
// The panel has its own suites; this one owns loading what it shows.
vi.mock('../configuration', () => ({
  AgentConfigurationPanel: ({ agentName }: { agentName?: string | null }) => <h2>{agentName}</h2>,
}))

it('explains a failed request and opens the configuration after a retry', async () => {
  const user = userEvent.setup()
  getComposer
    .mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 403 }), { message: 'Denied' }),
    )
    .mockResolvedValueOnce({ agent: { name: 'Researcher' }, agent_soul: {} })
  renderWithConsoleQuery(<AgentRosterConfigurationPanel agentId="agent-1" nodeId="node-1" open />)

  expect(await screen.findByRole('alert')).toHaveTextContent('common.api.actionFailed')
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  expect(await screen.findByRole('heading', { name: 'Researcher' })).toBeInTheDocument()
})

it('hides a previous node binding and retries the workflow composer for the current agent', async () => {
  const user = userEvent.setup()
  getWorkflowComposer
    .mockResolvedValueOnce({
      binding: { binding_type: 'roster_agent', agent_id: 'agent-1' },
      agent: { name: 'Previous' },
      agent_soul: {},
    })
    .mockResolvedValueOnce({
      binding: { binding_type: 'roster_agent', agent_id: 'agent-2' },
      agent: { name: 'Current' },
      agent_soul: {},
    })
  renderWithConsoleQuery(
    <AgentRosterConfigurationPanel appId="app-1" agentId="agent-2" nodeId="node-1" open />,
  )

  expect(await screen.findByRole('alert')).toHaveTextContent('agentRoster.roster.loadingError')
  expect(screen.queryByRole('heading', { name: 'Previous' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  expect(await screen.findByRole('heading', { name: 'Current' })).toBeInTheDocument()
  expect(getWorkflowComposer).toHaveBeenCalledTimes(2)
})
