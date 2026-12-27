import type { AgentAppPartial } from '@dify/contracts/api/console/agent/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import { zAgentAppComposerResponse } from '@dify/contracts/api/console/agent/zod.gen'
import { page } from 'vite-plus/test/browser'
import { consoleQuery } from '@/service/console'
import { prefetchQuery } from '@/service/prefetch-query'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { render } from '@/test/render-with-router'
import RosterPage from '../page'
import {
  difyRosterInfiniteOptions,
  getRosterRouteQueries,
  parseDifyRosterUrlQuery,
} from '../queries'

// boundary: build-time flag that is off in the test environment
vi.mock('../../feature-flag', () => ({ isAgentV2Enabled: () => true }))

const analyst = createAgentFixture({ id: '00000000-0000-4000-8000-000000000001', name: 'Analyst' })
const reviewer = createAgentFixture({
  id: '00000000-0000-4000-8000-000000000002',
  name: 'Reviewer',
})
const tagId = '00000000-0000-4000-8000-000000000011'

const rosterPage = (data: AgentAppPartial[]) => ({
  data,
  page: 1,
  limit: 30,
  total: data.length,
  has_more: false,
  publication_counts: { published: 3, drafts: 4 },
})

const fake = setupFakeApi({
  console: {
    agent: {
      get: () => rosterPage([analyst]),
      byAgentId: {
        get: () => analyst,
        composer: {
          get: () =>
            zAgentAppComposerResponse.parse({
              variant: 'agent_app',
              active_config_is_published: false,
              save_options: [],
              agent: {
                id: analyst.id,
                name: analyst.name,
                description: '',
                scope: 'roster',
                status: 'active',
              },
              agent_soul: { schema_version: 1 },
            }),
        },
        buildDraft: {
          get: () => {
            throw apiError({ status: 404, message: 'Not found' })
          },
        },
      },
    },
    tags: { get: () => [{ id: tagId, name: 'Research', type: 'agent' }] },
  },
})

async function renderRoster(searchParams = '', queryClient?: QueryClient, prefetch = false) {
  const { wrapper: ConsoleProvider, queryClient: client } = createConsoleQueryWrapper({
    queryClient,
  })
  if (prefetch) {
    await client.infiniteQuery(difyRosterInfiniteOptions(parseDifyRosterUrlQuery(searchParams)))
  }
  const { wrapper: UrlState } = createNuqsTestWrapper({ searchParams, hasMemory: true })
  await render(
    <ConsoleProvider>
      <UrlState>
        <div className="isolate flex h-screen flex-col">
          <RosterPage />
        </div>
      </UrlState>
    </ConsoleProvider>,
  )
}

const card = (name: string) => page.getByRole('listitem', { name })
const loading = () => page.getByRole('status', { name: 'common.loading' })

it.each([
  { name: 'the default view', searchParams: '' },
  {
    name: 'a filtered address',
    searchParams: `?keyword=ana&filter=drafts&created_by_me=true&tag_ids=${tagId}&sort_by=recently_created`,
  },
])('shows what the route requested for $name without asking again', async ({ searchParams }) => {
  const queryClient = createConsoleQueryClient()
  await Promise.all(
    getRosterRouteQueries(new URLSearchParams(searchParams)).map((query) =>
      prefetchQuery(queryClient, query),
    ),
  )

  await renderRoster(searchParams, queryClient)

  await expect.element(card('Analyst')).toBeVisible()
  expect(fake.console.agent.get).toHaveBeenCalledOnce()
})

it('keeps the toolbar usable and shows the skeleton while the first agents load', async () => {
  const roster = hold(fake.console.agent.get)
  await renderRoster()

  await expect.element(loading()).toBeInTheDocument()
  const list = page.getByRole('region', { name: 'agentRoster.roster.title' })
  await expect.element(list).toHaveAttribute('aria-busy', 'true')
  await expect
    .element(page.getByRole('radio', { name: 'agentRoster.roster.filters.drafts 0' }))
    .toBeEnabled()

  roster.resolve(rosterPage([analyst]))
  await expect.element(card('Analyst')).toBeVisible()
  await expect.element(list).toHaveAttribute('aria-busy', 'false')
  await expect
    .element(page.getByRole('radio', { name: 'agentRoster.roster.filters.drafts 4' }))
    .toBeVisible()
  expect(fake.console.agent.get).toHaveBeenCalledOnce()
})

it('keeps the current agents while a changed filter loads', async () => {
  await renderRoster('', undefined, true)
  await expect.element(card('Analyst')).toBeVisible()
  const filtered = hold(fake.console.agent.get)

  await page.getByRole('radio', { name: 'agentRoster.roster.filters.drafts 4' }).click()
  await expect
    .element(page.getByRole('region', { name: 'agentRoster.roster.title' }))
    .toHaveAttribute('aria-busy', 'true')
  await expect.element(card('Analyst')).toBeVisible()
  await expect.element(loading()).not.toBeInTheDocument()

  filtered.resolve(rosterPage([reviewer]))
  await expect.element(card('Reviewer')).toBeVisible()
  await expect.element(card('Analyst')).not.toBeInTheDocument()
})

it('shows the error after a changed filter fails once', async () => {
  await renderRoster('', undefined, true)
  await expect.element(card('Analyst')).toBeVisible()
  const requests = fake.console.agent.get.mock.calls.length
  const filtered = hold(fake.console.agent.get)
  const error = apiError({ status: 500, message: 'Unavailable' })
  fake.console.agent.get.mockRejectedValue(error)

  await page.getByRole('radio', { name: 'agentRoster.roster.filters.drafts 4' }).click()
  await expect
    .element(page.getByRole('region', { name: 'agentRoster.roster.title' }))
    .toHaveAttribute('aria-busy', 'true')
  await expect(filtered.arrived).resolves.toMatchObject({ query: { publication_status: 'drafts' } })
  filtered.reject(error)

  await expect
    .element(page.getByRole('alert', { name: 'agentRoster.roster.loadingError' }))
    .toBeVisible()
  expect(fake.console.agent.get).toHaveBeenCalledTimes(requests + 1)
})

it('offers a retry in the list when the agents fail to load', async () => {
  fake.console.agent.get.mockRejectedValueOnce(apiError({ status: 500, message: 'Unavailable' }))
  await renderRoster()

  await expect
    .element(page.getByRole('alert', { name: 'agentRoster.roster.loadingError' }))
    .toBeVisible()
  await page.getByRole('button', { name: 'common.operation.retry' }).click()

  await expect.element(card('Analyst')).toBeVisible()
})

it('replaces the error when the agents load without a retry', async () => {
  fake.console.agent.get.mockRejectedValueOnce(apiError({ status: 500, message: 'Unavailable' }))
  const queryClient = createConsoleQueryClient()
  await renderRoster('', queryClient)
  await expect
    .element(page.getByRole('alert', { name: 'agentRoster.roster.loadingError' }))
    .toBeVisible()

  await queryClient.invalidateQueries({ queryKey: consoleQuery.agent.get.key() })

  await expect.element(card('Analyst')).toBeVisible()
})

it('prefetches agent detail and configure queries on sustained card hover without requesting build draft', async () => {
  await renderRoster('', undefined, true)
  const link = card('Analyst').getByRole('link', { name: 'Analyst' })
  await expect.element(link).toBeVisible()

  await link.hover()

  await expect.poll(() => fake.console.agent.byAgentId.get.mock.calls.length).toBe(1)
  await expect.poll(() => fake.console.agent.byAgentId.composer.get.mock.calls.length).toBe(1)
  expect(fake.console.agent.byAgentId.get).toHaveBeenCalledWith({
    params: { agent_id: analyst.id },
  })
  expect(fake.console.agent.byAgentId.composer.get).toHaveBeenCalledWith({
    params: { agent_id: analyst.id },
  })
  expect(fake.console.agent.byAgentId.buildDraft.get).not.toHaveBeenCalled()
})
