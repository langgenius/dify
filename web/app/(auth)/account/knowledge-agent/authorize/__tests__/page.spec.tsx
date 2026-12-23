import { waitFor } from '@testing-library/react'
import { renderRoutePage } from '@/test/route-page'
import OldAuthorizePage from '../page'

it('redirects the old consent URL to the new page and keeps the query', async () => {
  const route = renderRoutePage(OldAuthorizePage, {
    path: '/account/knowledge-agent/authorize',
    url: '/account/knowledge-agent/authorize?client_id=dfokc_1&state=s-1',
  })

  await waitFor(() =>
    expect(route.url()).toBe('/account/mcp/authorize?client_id=dfokc_1&state=s-1'),
  )
})
