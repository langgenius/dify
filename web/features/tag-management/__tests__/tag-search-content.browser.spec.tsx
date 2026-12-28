import type { TagResponse as Tag, TagType } from '@dify/contracts/api/console/tags/types.gen'
import {
  Select,
  SelectFilterProvider,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
} from '@langgenius/dify-ui/select'
import { useMemo, useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { filterTagOption } from '../tag-option'
import { TagSearchContent } from '../tag-search-content'

const tags: Tag[] = [
  { id: 'frontend', name: 'Frontend', type: 'app' },
  { id: 'backend', name: 'Backend', type: 'app' },
]

// TagSearchContent consumes a controlled filterable Select. Keep only that primitive state here;
// tag filtering, resource selection and create-option construction belong to TagSelector.
function SearchContent({
  type,
  canBindOrUnbindTags,
  empty,
}: {
  type: TagType
  canBindOrUnbindTags?: boolean
  empty?: boolean
}) {
  const [selected, setSelected] = useState(['frontend'])
  const items = useMemo(() => (empty ? [] : tags.map((tag) => ({ ...tag, type }))), [empty, type])
  const selectItems = useMemo(
    () => items.map((tag) => ({ value: tag.id, label: tag.name })),
    [items],
  )
  return (
    <SelectFilterProvider filter={filterTagOption}>
      <Select<string, true>
        open
        items={selectItems}
        multiple
        value={selected}
        onValueChange={setSelected}
      >
        <SelectTrigger aria-label="Tags" />
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup aria-label="Tags">
              <TagSearchContent
                type={type}
                items={items}
                listLabel="Tags"
                canBindOrUnbindTags={canBindOrUnbindTags}
              />
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}

async function renderContent({
  permissions = ['app.tag.manage'],
  type = 'app',
  canBindOrUnbindTags,
  empty,
}: {
  permissions?: string[]
  type?: TagType
  canBindOrUnbindTags?: boolean
  empty?: boolean
} = {}) {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    workspacePermissionKeys: permissions,
  })
  return render(
    <ConsoleProvider>
      <SearchContent type={type} canBindOrUnbindTags={canBindOrUnbindTags} empty={empty} />
    </ConsoleProvider>,
  )
}

beforeEach(() => onTestFinished(guardUnexpectedFetch()))

it('lets tag managers select and deselect bindings in the draft', async () => {
  const screen = await renderContent()
  const frontend = screen.getByRole('option', { name: 'Frontend' })
  const backend = screen.getByRole('option', { name: 'Backend' })
  await expect.element(frontend).toHaveAttribute('aria-selected', 'true')
  await backend.click()
  await expect.element(backend).toHaveAttribute('aria-selected', 'true')
  await expect.element(frontend).toHaveAttribute('aria-selected', 'true')
  await backend.click()
  await expect.element(backend).toHaveAttribute('aria-selected', 'false')
})

it('keeps bindings read-only without management or binding permission', async () => {
  const screen = await renderContent({ permissions: [] })
  const backend = screen.getByRole('option', { name: 'Backend' })
  await expect.element(backend).toHaveAttribute('aria-disabled', 'true')
  const input = screen.getByRole('searchbox', { name: 'common.tag.searchTags' })
  await input.click()
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(input).toHaveAttribute('aria-activedescendant', backend.element().id)
  await userEvent.keyboard('{Enter}')
  await expect.element(backend).toHaveAttribute('aria-selected', 'false')
  await expect
    .element(screen.getByRole('option', { name: 'Frontend' }))
    .toHaveAttribute('aria-selected', 'true')
  await expect
    .element(screen.getByRole('button', { name: 'common.tag.manageTags' }))
    .not.toBeInTheDocument()
})

it('allows resource binding without exposing global tag management', async () => {
  const screen = await renderContent({ permissions: [], canBindOrUnbindTags: true })
  const backend = screen.getByRole('option', { name: 'Backend' })
  await backend.click()
  await expect.element(backend).toHaveAttribute('aria-selected', 'true')
  await expect
    .element(screen.getByRole('button', { name: 'common.tag.manageTags' }))
    .not.toBeInTheDocument()
})

it.each([
  { type: 'app' as const, permissions: ['app.tag.manage'] },
  { type: 'snippet' as const, permissions: ['snippets.create_and_modify'] },
])('exposes tag management to the $type permission owner', async ({ type, permissions }) => {
  const screen = await renderContent({ type, permissions })
  await expect.element(screen.getByRole('button', { name: 'common.tag.manageTags' })).toBeVisible()
})

it('explains an empty tag collection', async () => {
  const screen = await renderContent({ empty: true })
  await expect.element(screen.getByText('common.tag.noTag')).toBeVisible()
  await expect.element(screen.getByRole('option')).not.toBeInTheDocument()
})
