import { QueryClient } from '@tanstack/react-query'
import {
  appsListInfiniteOptions,
  appsStarredQueryOptions,
  buildAppListQueryInput,
} from '@/app/components/apps/queries'
import { datasetListInfiniteOptions } from '@/app/components/datasets/list/queries'
import { publishedAppsInfiniteOptions } from '@/app/components/explore/published-apps/queries'
import { difyRosterInfiniteOptions } from '@/features/agent-v2/roster/queries'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
} from '@/features/home/queries'
import { skillsListInfiniteOptions } from '@/features/skills/list/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { getLinkQueries } from '../route-prefetch'

vi.mock('@/features/agent-v2/feature-flag', () => ({ isAgentV2Enabled: () => true }))

const getKeys = (
  href: string,
  currentPathname = '/integrations',
  queryClient = new QueryClient(),
) =>
  getLinkQueries(href, currentPathname, { queryClient, locale: 'en-US' }).map(
    ({ queryKey }) => queryKey,
  )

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
])('requests what $href shows first, with its filters', ({ href, queries }) => {
  expect(getKeys(href)).toEqual(queries.map(({ queryKey }) => queryKey))
})

it('requests the home banners only when they are on', () => {
  const home = [homeExploreAppsQueryOptions('en-US'), homeRecentAppsQueryOptions()]
  expect(getKeys('/')).toEqual(home.map(({ queryKey }) => queryKey))

  const queryClient = new QueryClient()
  queryClient.setQueryData(
    systemFeaturesQueryOptions().queryKey,
    createSystemFeaturesFixture({ enable_explore_banner: true }),
  )
  expect(getKeys('/', '/apps', queryClient)).toEqual(
    [...home, homeExploreBannersQueryOptions('en-US')].map(({ queryKey }) => queryKey),
  )
})

it.each([
  { name: 'the open page', href: '/apps?category=workflow', currentPathname: '/apps' },
  { name: 'the external agents tab', href: '/agents?agent_type=external', currentPathname: '/' },
  { name: 'a page without a definition', href: '/my-apps', currentPathname: '/' },
  { name: 'another site', href: 'https://example.com/apps', currentPathname: '/' },
  { name: 'another site without a protocol', href: '//example.com/apps', currentPathname: '/' },
])('requests nothing for $name', ({ href, currentPathname }) => {
  expect(getKeys(href, currentPathname)).toEqual([])
})
