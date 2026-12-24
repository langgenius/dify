import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { seedDatasetCardPrefetch } from '@/test/console/datasets'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createTestNavigation } from '@/test/next-navigation'
import { DatasetACLPermission } from '@/utils/permission'
import DatasetCard from '../index'

const centerOf = (element: Element) => {
  const rect = element.getBoundingClientRect()
  return [rect.left + rect.width / 2, rect.top + rect.height / 2] as const
}

it('makes the whole card the entry while footer details and tags stay separate controls', async () => {
  // Real layout proves the stretched entry, the unclipped card focus, and the pointer targets of
  // controls positioned above it.
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1', timezone: 'Asia/Shanghai' },
    systemFeatures: { rbac_enabled: true },
  })
  queryClient.setQueryData(
    consoleQuery.tags.get.queryOptions({ input: { query: { type: 'knowledge' } } }).queryKey,
    [],
  )
  const dataset = createDatasetFixture({
    permission_keys: [DatasetACLPermission.Edit],
    document_count: 3,
  })
  seedDatasetCardPrefetch(queryClient, dataset)
  const screen = await render(
    <Providers>
      <button type="button">Before dataset</button>
      <ul className="mt-4 grid w-80 p-4">
        <DatasetCard onDelete={vi.fn()} dataset={dataset} />
      </ul>
    </Providers>,
    { wrapper: createTestNavigation({ url: '/datasets' }).NavigationProvider },
  )

  const link = screen.getByRole('link', { name: 'Test Dataset' })
  const card = link.element().closest('li')!
  screen.getByRole('button', { name: 'Before dataset' }).element().focus()
  await userEvent.keyboard('{Tab}')
  await expect.element(link).toHaveFocus()
  await expect.poll(() => getComputedStyle(card, '::after').outlineStyle).toBe('solid')
  expect(getComputedStyle(card, '::after').outlineWidth).toBe('2px')
  expect(getComputedStyle(card, '::after').outlineOffset).toBe('-2px')

  await userEvent.keyboard('{Tab}')
  await expect
    .element(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))
    .toHaveFocus()
  await userEvent.keyboard('{Tab}')
  const tags = screen.getByRole('combobox', { name: /^common.tag/ })
  await expect.element(tags).toHaveFocus()
  expect(getComputedStyle(card, '::after').outlineStyle).toBe('none')

  const documents = screen.getByRole('button', { name: /common.datasetMenus.documents$/ })
  for (const control of [tags.element(), documents.element()]) {
    const target = document.elementFromPoint(...centerOf(control))
    expect(control.contains(target)).toBe(true)
    expect(target?.closest('a')).toBeNull()
  }
  const updated = screen.getByText(/^dataset.updated /).element()
  expect(document.elementFromPoint(...centerOf(updated))?.closest('a')).toBe(link.element())

  await userEvent.click(documents)
  await expect
    .element(screen.getByRole('dialog', { name: 'common.datasetMenus.documents' }))
    .toBeVisible()
})

it('keeps a long footer on one row below the tags in a narrow fixed-height card', async () => {
  // Real layout proves the fixed card height cannot push a wrapped footer into the tag row.
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1' },
    systemFeatures: { rbac_enabled: true },
  })
  queryClient.setQueryData(
    consoleQuery.tags.get.queryOptions({ input: { query: { type: 'knowledge' } } }).queryKey,
    [],
  )
  const screen = await render(
    <Providers>
      <ul className="grid w-60">
        <DatasetCard
          onDelete={vi.fn()}
          dataset={createDatasetFixture({
            permission_keys: [DatasetACLPermission.Edit],
            document_count: 56789,
            total_available_documents: 12345,
            app_count: 9999,
          })}
        />
      </ul>
    </Providers>,
    { wrapper: createTestNavigation({ url: '/datasets' }).NavigationProvider },
  )

  const tags = screen.getByRole('combobox', { name: /^common.tag/ }).element()
  const documents = screen.getByRole('button', { name: /common.datasetMenus.documents$/ }).element()
  const updated = screen.getByText(/^dataset.updated /).element()
  const card = documents.closest('li')!.getBoundingClientRect()
  expect(documents.getBoundingClientRect().top).toBeGreaterThanOrEqual(
    tags.getBoundingClientRect().bottom,
  )
  expect(updated.getBoundingClientRect().height).toBeLessThanOrEqual(16)
  expect(updated.getBoundingClientRect().right).toBeLessThanOrEqual(card.right)
})

it('fades unavailable content while the status badge stays legible and the footer still opens the dataset', async () => {
  // Real CSS proves the dimming reaches the content parts but not the corner status.
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1' },
    systemFeatures: { rbac_enabled: true },
  })
  queryClient.setQueryData(
    consoleQuery.tags.get.queryOptions({ input: { query: { type: 'knowledge' } } }).queryKey,
    [],
  )
  const screen = await render(
    <Providers>
      <ul className="grid w-80">
        <DatasetCard
          onDelete={vi.fn()}
          dataset={createDatasetFixture({
            embedding_available: false,
            permission_keys: [DatasetACLPermission.Edit],
          })}
        />
      </ul>
    </Providers>,
    { wrapper: createTestNavigation({ url: '/datasets' }).NavigationProvider },
  )

  const card = screen.getByRole('listitem').element()
  const link = screen.getByRole('link', { name: 'Test Dataset' }).element()
  const status = screen.getByText('dataset.cornerLabel.unavailable').element()
  const fadedAncestorOpacity = (element: Element) => {
    for (let node = element.parentElement; node && node !== card; node = node.parentElement) {
      const { opacity } = getComputedStyle(node)
      if (opacity !== '1') return opacity
    }
    return getComputedStyle(element).opacity
  }
  const title = screen.getByRole('heading', { name: 'Test Dataset' }).element()
  const tags = screen.getByRole('combobox', { name: /^common.tag/ }).element()
  const updated = screen.getByText(/^dataset.updated /).element()
  expect(fadedAncestorOpacity(title)).toBe('0.3')
  expect(fadedAncestorOpacity(tags)).toBe('0.3')
  expect(fadedAncestorOpacity(updated)).toBe('0.3')
  expect(fadedAncestorOpacity(status)).toBe('1')

  // Faded footer text still opens the dataset while its detail buttons stay their own targets.
  expect(link.contains(document.elementFromPoint(...centerOf(updated)))).toBe(true)
  const documents = screen.getByRole('button', { name: /common.datasetMenus.documents$/ }).element()
  expect(documents.contains(document.elementFromPoint(...centerOf(documents)))).toBe(true)
})

it('returns focus after renaming is cancelled and resets the draft on reopening', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1' },
    systemFeatures: { rbac_enabled: true },
  })
  queryClient.setQueryData(
    consoleQuery.tags.get.queryOptions({ input: { query: { type: 'knowledge' } } }).queryKey,
    [],
  )
  const dataset = createDatasetFixture({ permission_keys: [DatasetACLPermission.Edit] })
  seedDatasetCardPrefetch(queryClient, dataset)
  const screen = await render(
    <Providers>
      <ul className="grid w-80 p-4">
        <DatasetCard onDelete={vi.fn()} dataset={dataset} />
      </ul>
    </Providers>,
    { wrapper: createTestNavigation({ url: '/datasets' }).NavigationProvider },
  )
  const trigger = screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ })
  const open = async () => {
    await screen.getByRole('link', { name: 'Test Dataset' }).hover()
    await trigger.click()
    await screen.getByRole('menuitem', { name: 'common.operation.edit', exact: true }).click()
    await expect
      .element(screen.getByRole('dialog', { name: 'datasetSettings.title' }))
      .toBeVisible()
  }
  await open()
  const name = screen.getByRole('textbox', { name: 'datasetSettings.form.name', exact: true })
  await name.fill('Unsaved draft')
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
  await open()
  await expect.element(name).toHaveValue('Test Dataset')
})

afterEach(() => vi.unstubAllGlobals())
