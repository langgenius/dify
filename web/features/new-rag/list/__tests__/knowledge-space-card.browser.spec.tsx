import type { KnowledgeFsSpaceListItemResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import { userEvent } from 'vite-plus/test/browser'
import { PREFETCH_INTENT_DELAY_MS } from '@/hooks/use-prefetch-on-intent'
import { consoleQuery } from '@/service/console'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { render } from '@/test/render-with-router'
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

const knowledgeSpaceDetail = {
  control_space_id: knowledgeSpace.control_space_id,
  created_at: knowledgeSpace.created_at,
  knowledge_space_id: knowledgeSpace.knowledge_space_id,
  owner_account_id: knowledgeSpace.owner_account_id,
  permission_keys: knowledgeSpace.permission_keys,
  resource_version: knowledgeSpace.resource_version,
  state: knowledgeSpace.state,
  technical_status: knowledgeSpace.technical_status,
  technical_summary: null,
  updated_at: knowledgeSpace.updated_at,
  visibility: knowledgeSpace.visibility,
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
  queryClient.setQueryData(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.get.queryKey({
      input: { params: { control_space_id: knowledgeSpace.control_space_id } },
    }),
    knowledgeSpaceDetail,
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

const cardOutlineStyle = (card: Element) => getComputedStyle(card, '::after').outlineStyle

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
  await expect.poll(() => cardOutlineStyle(card)).toBe('solid')
  expect(getComputedStyle(card, '::after').outlineWidth).toBe('2px')
  expect(getComputedStyle(card, '::after').outlineOffset).toBe('-2px')

  await userEvent.keyboard('{Tab}')
  await expect.element(more).toHaveFocus()
  expect(more.element().checkVisibility({ opacityProperty: true })).toBe(true)
  await expect.poll(() => cardOutlineStyle(card)).toBe('none')

  await userEvent.keyboard('{Tab}')
  await expect.element(tags).toHaveFocus()
  expect(cardOutlineStyle(card)).toBe('none')
  expect(getComputedStyle(tags.element()).outlineStyle).toBe('solid')
  expect(getComputedStyle(tags.element()).outlineWidth).toBe('2px')

  for (const control of [tags.element(), more.element()]) {
    const target = document.elementFromPoint(...centerOf(control))
    expect(control.contains(target)).toBe(true)
  }
  const footer = screen.getByText('12').element()
  expect(link.element().contains(document.elementFromPoint(...centerOf(footer)))).toBe(true)

  more.element().focus()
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
  expect(Math.round(tags.getBoundingClientRect().top - card.top)).toBe(103)
  await userEvent.hover(screen.getByRole('button', { name: 'Before card' }))
  expect(link.element().contains(document.elementFromPoint(...centerOf(more)))).toBe(true)
  await userEvent.hover(link)
  await expect.poll(() => more.contains(document.elementFromPoint(...centerOf(more)))).toBe(true)
})

it('prefetches active knowledge spaces on sustained hover and skips fast sweeps and provisioning spaces', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  const activeSpace: KnowledgeFsSpaceListItemResponse = {
    ...knowledgeSpace,
    control_space_id: TEST_DATASET_ID,
    knowledge_space_id: TEST_DATASET_ID,
    technical_summary: {
      ...knowledgeSpace.technical_summary!,
      knowledge_space_id: TEST_DATASET_ID,
      name: 'Active Knowledge Space',
    },
  }
  const provisioningSpace: KnowledgeFsSpaceListItemResponse = {
    ...knowledgeSpace,
    control_space_id: '00000000-0000-4000-8000-000000000099',
    knowledge_space_id: '00000000-0000-4000-8000-000000000099',
    state: 'provisioning',
    technical_summary: {
      ...knowledgeSpace.technical_summary!,
      knowledge_space_id: '00000000-0000-4000-8000-000000000099',
      name: 'Provisioning Knowledge Space',
    },
  }

  const fake = installFakeApi({
    console: {
      knowledgeFs: {
        spaces: {
          byControlSpaceId: {
            get: ({ params }) =>
              params.control_space_id === activeSpace.control_space_id
                ? activeSpace
                : provisioningSpace,
          },
        },
      },
      tags: {
        get: () => [{ id: 'tag-1', name: 'Support', type: 'knowledge', binding_count: '1' }],
      },
    },
  })
  onTestFinished(fake)

  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    workspacePermissionKeys: [],
  })
  const screen = await render(
    <Providers>
      <ul className="mt-4 grid w-80 gap-4 p-4">
        <KnowledgeSpaceCard
          onDelete={vi.fn()}
          knowledgeSpace={activeSpace}
          onOpenTagManagement={vi.fn()}
        />
        <KnowledgeSpaceCard
          onDelete={vi.fn()}
          knowledgeSpace={provisioningSpace}
          onOpenTagManagement={vi.fn()}
        />
      </ul>
    </Providers>,
  )

  const activeLink = screen.getByRole('link', { name: 'Active Knowledge Space' })
  const provisioningLink = screen.getByRole('link', { name: 'Provisioning Knowledge Space' })
  const expectedKey = consoleQuery.knowledgeFs.spaces.byControlSpaceId.get.queryKey({
    input: { params: { control_space_id: TEST_DATASET_ID } },
  })

  // Fast sweep triggers 0 prefetch calls.
  activeLink.element().dispatchEvent(new PointerEvent('pointerenter', { bubbles: true }))
  activeLink.element().dispatchEvent(new PointerEvent('pointerleave', { bubbles: true }))
  await vi.advanceTimersByTimeAsync(PREFETCH_INTENT_DELAY_MS + 30)
  expect(fake.console.knowledgeFs.spaces.byControlSpaceId.get).not.toHaveBeenCalled()

  // Sustained hover populates exact destination query key.
  await userEvent.hover(activeLink)
  await vi.advanceTimersByTimeAsync(PREFETCH_INTENT_DELAY_MS)
  await expect
    .poll(() => fake.console.knowledgeFs.spaces.byControlSpaceId.get.mock.calls.length)
    .toBe(1)
  await expect
    .poll(() => queryClient.getQueryData(expectedKey))
    .toMatchObject({ control_space_id: TEST_DATASET_ID })

  // Repeat hover within staleTime triggers 0 extra network requests.
  await userEvent.hover(provisioningLink)
  await userEvent.hover(activeLink)
  await vi.advanceTimersByTimeAsync(PREFETCH_INTENT_DELAY_MS + 30)
  expect(fake.console.knowledgeFs.spaces.byControlSpaceId.get).toHaveBeenCalledTimes(1)

  // Provisioning card hover/focus never triggers prefetch.
  provisioningLink.element().focus()
  await userEvent.hover(provisioningLink)
  await vi.advanceTimersByTimeAsync(PREFETCH_INTENT_DELAY_MS + 30)
  expect(fake.console.knowledgeFs.spaces.byControlSpaceId.get).toHaveBeenCalledTimes(1)
})
