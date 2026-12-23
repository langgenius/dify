import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { AgentRosterConfigurationPanel } from '../roster-panel'

const getComposer = vi.hoisted(() => vi.fn())
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.byAgentId.composer.get': getComposer,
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
