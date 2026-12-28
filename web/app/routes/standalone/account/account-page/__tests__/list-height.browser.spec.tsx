import type {
  AccountMcpConnectionResponse,
  PersonalAccessTokenResponse,
} from '@dify/contracts/api/console/account/types.gen'
import type { ReactElement } from 'react'
import type { FakeApi } from '@/test/fake-api'
import { page } from 'vite-plus/test/browser'
import { seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { installFakeApi } from '@/test/fake-api'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { createTestQueryClient } from '@/test/query-client'
import McpConnections from '../mcp-connections'
import PersonalAccessTokens from '../personal-access-tokens'
import {
  renderWithTokenMessages as render,
  token,
} from '../personal-access-tokens/__tests__/browser-test-env'

vi.unmock('react-i18next')

const AGENT_LIMIT = 50
const TOKENS_PER_PAGE = 20

const agents = (count: number): AccountMcpConnectionResponse[] =>
  Array.from({ length: count }, (_, index) => ({
    id: `grant-${index + 1}`,
    name: `Agent ${index + 1}`,
    workspace_id: null,
    scopes: ['openapi:read'],
    created_at: '2026-12-01T00:00:00Z',
    expires_at: '2027-01-10T00:00:00Z',
    last_used_at: null,
  }))

const tokens = (count: number): PersonalAccessTokenResponse[] =>
  Array.from({ length: count }, (_, index) => ({
    ...token,
    id: `019a0000-0000-7000-8000-${String(index + 1).padStart(12, '0')}`,
    name: `Token ${index + 1}`,
  }))

async function renderList(ui: ReactElement, console: NonNullable<FakeApi['console']>) {
  onTestFinished(installFakeApi({ console }))
  await page.viewport(1100, 800)
  const client = createTestQueryClient()
  seedSystemFeatures(client)
  const { wrapper: UrlState } = createNuqsTestWrapper()
  const screen = await render(
    <QueryClientTestProvider queryClient={client}>
      <UrlState>{ui}</UrlState>
    </QueryClientTestProvider>,
  )
  const table = screen.getByRole('table')
  await expect.element(table).toHaveAttribute('aria-busy', 'false')
  return { screen, frame: table.element().parentElement! }
}

const renderAgents = (count: number) =>
  renderList(<McpConnections />, {
    account: {
      mcpServer: { connections: { get: () => ({ data: agents(count), limit: AGENT_LIMIT }) } },
    },
    workspaces: { get: () => ({ workspaces: [] }) },
  })

const renderTokens = (count: number) =>
  renderList(<PersonalAccessTokens />, {
    account: {
      personalAccessTokens: {
        get: () => ({
          data: tokens(count),
          page: 1,
          limit: TOKENS_PER_PAGE,
          total: count,
          has_more: false,
        }),
      },
    },
  })

it.each([
  { list: 'agents', renderRows: renderAgents },
  { list: 'tokens', renderRows: renderTokens },
])('ends the $list list at its last row when it is short', async ({ renderRows }) => {
  const { frame } = await renderRows(2)

  const lastRow = frame.querySelector('tbody tr:last-child')!
  const gap = frame.getBoundingClientRect().bottom - lastRow.getBoundingClientRect().bottom
  expect(Math.abs(gap)).toBeLessThanOrEqual(frame.offsetHeight - frame.clientHeight)
  expect(frame.scrollHeight).toBe(frame.clientHeight)
})

it('leaves no room for page buttons when every token fits on one page', async () => {
  const { screen, frame } = await renderTokens(2)

  const section = screen.getByRole('region', { name: 'Personal access tokens' }).element()
  expect(section.getBoundingClientRect().bottom).toBe(frame.getBoundingClientRect().bottom)
})

it.each([
  { list: 'agents', renderRows: renderAgents, count: AGENT_LIMIT, last: 'Disconnect Agent 50' },
  { list: 'tokens', renderRows: renderTokens, count: TOKENS_PER_PAGE, last: 'Token 20' },
])('scrolls a long $list list under its header', async ({ renderRows, count, last }) => {
  const { screen, frame } = await renderRows(count)
  const header = frame.querySelector('th')!
  const headerTop = header.getBoundingClientRect().top

  expect(frame.clientHeight).toBeLessThan(window.innerHeight)
  expect(frame.scrollHeight).toBeGreaterThan(frame.clientHeight)
  frame.scrollTop = frame.scrollHeight

  await expect.element(screen.getByRole('button', { name: last, exact: true })).toBeInViewport()
  expect(header.getBoundingClientRect().top).toBe(headerTop)
})
