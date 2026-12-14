import type { consoleClient } from '@/service/console'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { renderWorkflowBrowserComponent as render } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import { setupFakeApi } from '@/test/fake-api'
import Snippets from '../index'

type SnippetItem = Awaited<
  ReturnType<typeof consoleClient.workspaces.current.customizedSnippets.get>
>['data'][number]

const snippet = (index: number): SnippetItem => ({
  author_name: 'Alice',
  created_at: 1,
  created_by: 'user-1',
  description: '',
  icon_info: null,
  id: `snippet-${index}`,
  is_published: true,
  name: `Snippet ${index}`,
  tags: [],
  type: 'group',
  updated_at: 2,
  updated_by: 'user-1',
  use_count: 0,
  version: 1,
})

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        customizedSnippets: {
          get: (input) =>
            input?.query?.page === 1
              ? {
                  data: Array.from({ length: 30 }, (_, index) => snippet(index + 1)),
                  has_more: true,
                  limit: 30,
                  page: 1,
                  total: 31,
                }
              : { data: [snippet(31)], has_more: false, limit: 30, page: 2, total: 31 },
        },
      },
    },
    tags: { get: () => [] },
  },
}))

const requestedPages = (keyword?: string) =>
  fake.console.workspaces.current.customizedSnippets.get.mock.calls
    .filter(([input]) => input?.query?.keyword === keyword)
    .map(([input]) => input?.query?.page)

const nextFrames = () =>
  new Promise<void>((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
  )

function SearchableSnippets() {
  const [searchText, setSearchText] = useState('')
  return <Snippets searchText={searchText} onSearchTextChange={setSearchText} />
}

it('requests the next page only after the list scrolls near its end', async () => {
  await render(<Snippets searchText="" />)
  const lastOfFirstPage = page.getByRole('button', { name: 'Snippet 30', exact: true })
  await expect.element(lastOfFirstPage).toBeInTheDocument()
  await nextFrames()
  expect(requestedPages()).toEqual([1])

  lastOfFirstPage.element().scrollIntoView({ block: 'end' })

  await expect
    .element(page.getByRole('button', { name: 'Snippet 31', exact: true }))
    .toBeInTheDocument()
  expect(requestedPages()).toEqual([1, 2])
})

it('starts a new search from the top instead of loading pages under the old scroll position', async () => {
  await render(<SearchableSnippets />)
  const lastOfFirstPage = page.getByRole('button', { name: 'Snippet 30', exact: true })
  await expect.element(lastOfFirstPage).toBeInTheDocument()
  lastOfFirstPage.element().scrollIntoView({ block: 'end' })
  const lastSnippet = page.getByRole('button', { name: 'Snippet 31', exact: true })
  await expect.element(lastSnippet).toBeInTheDocument()
  lastSnippet.element().scrollIntoView({ block: 'end' })

  await userEvent.type(page.getByRole('searchbox'), 'Snippet')

  await expect.poll(() => requestedPages('Snippet')).toEqual([1])
  await expect.element(page.getByRole('button', { name: 'Snippet 1', exact: true })).toBeVisible()
  await nextFrames()
  expect(requestedPages('Snippet')).toEqual([1])
})
