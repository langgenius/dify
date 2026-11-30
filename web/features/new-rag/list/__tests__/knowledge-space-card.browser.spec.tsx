import type { KnowledgeFsSpaceListItemResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { KnowledgeSpaceCard } from '../knowledge-space-card'

const knowledgeSpace: KnowledgeFsSpaceListItemResponse = {
  control_space_id: 'space-1',
  created_at: '2026-07-15T00:00:00Z',
  knowledge_space_id: 'space-1',
  linked_apps: 2,
  owner_account_id: 'account-1',
  permission_keys: ['knowledge_space_read', 'knowledge_space_edit', 'knowledge_space_delete'],
  resource_version: 1,
  state: 'active',
  tags: [{ id: 'tag-1', name: 'Support' }],
  technical_status: 'available',
  technical_summary: {
    description: 'Answers for customer support and onboarding questions',
    document_count: 12,
    icon: null,
    knowledge_space_id: 'space-1',
    name: 'A knowledge base name long enough to be truncated inside the card heading',
    revision: 1,
    slug: 'support',
  },
  updated_at: '2026-07-18T00:00:00Z',
  visibility: 'only_me',
}

const renderCard = async () => {
  onTestFinished(guardUnexpectedFetch())
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    workspacePermissionKeys: [],
  })
  queryClient.setQueryData(
    consoleQuery.tags.get.queryOptions({ input: { query: { type: 'knowledge' } } }).queryKey,
    [{ id: 'tag-1', name: 'Support', type: 'knowledge', binding_count: '1' }],
  )
  return render(
    <Providers>
      <button type="button">Before card</button>
      <ul className="mt-4 grid w-80 p-4">
        <KnowledgeSpaceCard
          onDelete={vi.fn()}
          knowledgeSpace={knowledgeSpace}
          onOpenTagManagement={vi.fn()}
        />
      </ul>
    </Providers>,
  )
}

const cardRingShadow = (card: Element) => getComputedStyle(card, '::after').boxShadow

const centerOf = (element: Element) => {
  const rect = element.getBoundingClientRect()
  return [rect.left + rect.width / 2, rect.top + rect.height / 2] as const
}

it('draws the card focus inside the clipped card and leaves inner controls their own focus', async () => {
  // Real layout proves the card focus is not clipped by the rounded overflow container and that
  // inner controls stay separate pointer targets above the stretched link.
  const screen = await renderCard()
  const link = screen.getByRole('link', { name: knowledgeSpace.technical_summary!.name })
  const card = screen.getByRole('listitem').element()
  const tags = screen.getByRole('combobox', { name: /^Support:/ })
  const more = screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ })

  screen.getByRole('button', { name: 'Before card' }).element().focus()
  await userEvent.keyboard('{Tab}')
  await expect.element(link).toHaveFocus()
  await expect.poll(() => cardRingShadow(card)).toContain('inset')

  await userEvent.keyboard('{Tab}')
  await expect.element(tags).toHaveFocus()
  await expect.poll(() => cardRingShadow(card)).toBe('none')
  expect(getComputedStyle(tags.element()).boxShadow).not.toBe('none')

  await userEvent.keyboard('{Tab}')
  await expect.element(more).toHaveFocus()
  expect(more.element().checkVisibility({ opacityProperty: true })).toBe(true)
  expect(cardRingShadow(card)).toBe('none')

  for (const control of [tags.element(), more.element()]) {
    const target = document.elementFromPoint(...centerOf(control))
    expect(control.contains(target)).toBe(true)
  }
  const footer = screen.getByText('12').element()
  expect(link.element().contains(document.elementFromPoint(...centerOf(footer)))).toBe(true)

  await userEvent.keyboard('{Enter}')
  await expect
    .element(screen.getByRole('menuitem', { name: 'common.operation.delete' }))
    .toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(more).toHaveFocus()
})

it('keeps the shared card height and tag row and hides actions from the pointer until revealed', async () => {
  // Real layout pins the card height and tag row shared with app and dataset cards.
  const screen = await renderCard()
  const link = screen.getByRole('link', { name: knowledgeSpace.technical_summary!.name })
  const card = screen.getByRole('listitem').element().getBoundingClientRect()
  const more = screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }).element()
  const tags = screen.getByRole('combobox', { name: /^Support:/ }).element()

  expect(Math.round(card.height)).toBe(166)
  expect(Math.round(tags.getBoundingClientRect().top - card.top)).toBe(105)
  await userEvent.hover(screen.getByRole('button', { name: 'Before card' }))
  expect(link.element().contains(document.elementFromPoint(...centerOf(more)))).toBe(true)
  await userEvent.hover(link)
  await expect.poll(() => more.contains(document.elementFromPoint(...centerOf(more)))).toBe(true)
})
