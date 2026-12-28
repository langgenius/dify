import { resolveRouteTitle, routeTitle } from '@/app/routes/title'
import common from '../locales/en-US/common.json'

vi.mock('@/i18n/locale-files', () => import('@/test/locale-files'))

it('resolves a route title descriptor from the requested namespace and selector', async () => {
  await expect(
    resolveRouteTitle(
      routeTitle('common', ($) => $['operation.save']),
      { params: {}, searchParams: new URLSearchParams() },
    ),
  ).resolves.toBe(common['operation.save'])
})
