import { resolveRouteTitle, routeTitle } from '@/app/routes/title'
import common from '../locales/en-US/common.json'

it('resolves a route title descriptor from the requested namespace and selector', async () => {
  await expect(
    resolveRouteTitle(
      routeTitle('common', ($) => $['operation.save']),
      { params: {}, searchParams: new URLSearchParams() },
    ),
  ).resolves.toBe(common['operation.save'])
})
