import { waitFor } from '@testing-library/react'
import { renderRoutePage } from '@/test/route-page'
import Page from './page'

it('redirects legacy snippet detail routes to orchestrate', async () => {
  const route = renderRoutePage(Page, {
    path: '/snippets/:snippetId',
    url: '/snippets/snippet-1',
  })

  await waitFor(() => expect(route.url()).toBe('/snippets/snippet-1/orchestrate'))
})
