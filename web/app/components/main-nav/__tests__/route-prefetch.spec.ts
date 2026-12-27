import { QueryClient } from '@tanstack/react-query'
import {
  appsListInfiniteOptions,
  appsStarredQueryOptions,
  buildAppListQueryInput,
} from '@/app/components/apps/queries'
import { datasetListInfiniteOptions } from '@/app/components/datasets/list/queries'
import { learnDifyQueryOptions } from '@/app/components/explore/learn-dify/queries'
import { LEARN_DIFY_HIDDEN_STORAGE_KEY } from '@/app/components/explore/learn-dify/storage'
import { publishedAppsInfiniteOptions } from '@/app/components/explore/published-apps/queries'
import { difyRosterInfiniteOptions } from '@/features/agent-v2/roster/queries'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
} from '@/features/home/queries'
import { skillsListInfiniteOptions } from '@/features/skills/list/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { getLinkQueries } from '../route-prefetch'

vi.mock('@/features/agent-v2/feature-flag', () => ({ isAgentV2Enabled: () => true }))

const getKeys = (href: string, queryClient = new QueryClient()) =>
  getLinkQueries(href, { queryClient, locale: 'en-US' }).map(({ queryKey }) => queryKey)

const studioQuery = buildAppListQueryInput({
  category: 'workflow',
  creatorIDs: [],
  keywords: '',
  sort_by: 'last_modified',
  tagIDs: ['t1', 't2'],
})

it.each([
  {
    href: '/apps?category=workflow&tagIDs=t1;t2',
    queries: [appsListInfiniteOptions(studioQuery), appsStarredQueryOptions(studioQuery)],
  },
  {
    href: '/datasets?creator_ids=u1',
    queries: [
      datasetListInfiniteOptions({
        creatorIds: ['u1'],
        includeAll: false,
        keyword: '',
        tagIds: [],
      }),
    ],
  },
  {
    href: '/agents?filter=drafts',
    queries: [
      difyRosterInfiniteOptions({
        keyword: '',
        tagIds: [],
        createdByMe: false,
        filter: 'drafts',
        sortBy: 'last_modified',
      }),
    ],
  },
  { href: '/skills', queries: [skillsListInfiniteOptions({ keyword: '', selectedTags: [] })] },
  {
    href: '/published-apps',
    queries: [publishedAppsInfiniteOptions({ category: 'all', sortBy: 'recently_created' })],
  },
  {
    href: '/agents/agent-1/configure',
    queries: [
      consoleQuery.agent.byAgentId.composer.get.queryOptions({
        input: { params: { agent_id: 'agent-1' } },
      }),
    ],
  },
  {
    href: '/integrations/model-provider',
    queries: [consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions()],
  },
])('requests what $href shows first, with its filters', ({ href, queries }) => {
  expect(getKeys(href)).toEqual(queries.map(({ queryKey }) => queryKey))
})

it('requests the home banners only when they are on', () => {
  const home = [homeExploreAppsQueryOptions('en-US'), homeRecentAppsQueryOptions()]
  expect(getKeys('/')).toEqual(home.map(({ queryKey }) => queryKey))

  const queryClient = new QueryClient()
  queryClient.setQueryData(
    systemFeaturesQueryOptions().queryKey,
    createSystemFeaturesFixture({ enable_explore_banner: true, enable_learn_app: false }),
  )
  expect(getKeys('/', queryClient)).toEqual(
    [...home, homeExploreBannersQueryOptions('en-US')].map(({ queryKey }) => queryKey),
  )
})

it('requests the home lessons only when they are on and not hidden', () => {
  const queryClient = new QueryClient()
  queryClient.setQueryData(
    systemFeaturesQueryOptions().queryKey,
    createSystemFeaturesFixture({ enable_learn_app: true }),
  )
  const { queryKey } = learnDifyQueryOptions('en-US')
  expect(getKeys('/', queryClient)).toContainEqual(queryKey)

  localStorage.setItem(LEARN_DIFY_HIDDEN_STORAGE_KEY, 'true')
  expect(getKeys('/', queryClient)).not.toContainEqual(queryKey)
})

it.each([
  { name: 'the external agents tab', href: '/agents?agent_type=external' },
  { name: 'the agent view of knowledge', href: '/datasets?view=agent' },
  { name: 'an integration without early requests', href: '/integrations/tools/mcp' },
  { name: 'a page without a definition', href: '/my-apps' },
  { name: 'another site', href: 'https://example.com/apps' },
  { name: 'another site without a protocol', href: '//example.com/apps' },
])('requests nothing for $name', ({ href }) => {
  expect(getKeys(href)).toEqual([])
})
