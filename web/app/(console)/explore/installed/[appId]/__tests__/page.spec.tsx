import { waitFor } from '@testing-library/react'
import { renderRoutePage } from '@/test/route-page'
import InstalledApp from '../page'

it('redirects the legacy installed app route to the canonical one', async () => {
  const route = renderRoutePage(InstalledApp, {
    path: '/explore/installed/:appId',
    url: '/explore/installed/installed-1',
  })

  await waitFor(() => expect(route.url()).toBe('/installed/installed-1'))
})
