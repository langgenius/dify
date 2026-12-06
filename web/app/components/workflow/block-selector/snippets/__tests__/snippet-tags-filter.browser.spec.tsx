import type { TagResponse as Tag } from '@dify/contracts/api/console/tags/types.gen'
import type { ComponentProps } from 'react'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { renderWithTags } from '@/test/tag-management'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import SnippetTagsFilter from '../snippet-tags-filter'

const tags: Tag[] = [
  { id: 'tag-1', name: 'Sales', type: 'snippet', binding_count: '' },
  { id: 'tag-2', name: 'Support', type: 'snippet', binding_count: '' },
]

function Owner({ value = [], embedded }: Partial<ComponentProps<typeof SnippetTagsFilter>>) {
  const [selected, setSelected] = useState(value)
  return <SnippetTagsFilter embedded={embedded} value={selected} onChange={setSelected} />
}

// Mirrors the block selector: the filter sits beside the snippet search inside an outer popover.
function NestedOwner() {
  return (
    <Popover>
      <PopoverTrigger>Open block selector</PopoverTrigger>
      <PopoverContent aria-label="Block selector">
        <div className="flex items-center">
          <input type="search" aria-label="Search snippets" />
          <Owner embedded />
        </div>
      </PopoverContent>
    </Popover>
  )
}

const trigger = (name = 'common.tag.placeholder') =>
  page.getByRole('combobox', { name, exact: true })
const search = () => page.getByRole('combobox', { name: 'pluginTags.searchTags' })
const option = (name: string) => page.getByRole('option', { name })

beforeEach(() => onTestFinished(guardUnexpectedFetch()))

it('names the trigger by its visible count and purpose while toggling tags', async () => {
  await renderWithTags(<Owner embedded value={['tag-1']} />, tags)
  await expect.element(trigger('1 common.tag.placeholder')).toHaveTextContent('1')
  await trigger('1 common.tag.placeholder').click()
  await option('Support').click()
  await expect.element(trigger('2 common.tag.placeholder')).toHaveTextContent('2')
  await option('Sales').click()
  await expect.element(trigger('1 common.tag.placeholder')).toHaveTextContent('1')
  await expect.element(option('Sales')).toHaveAttribute('aria-selected', 'false')
})

it('filters tags by the typed query and shows the empty state', async () => {
  await renderWithTags(<Owner />, tags)
  await trigger().click()
  await search().fill('SUP')
  await expect.element(option('Support')).toBeVisible()
  await expect.element(option('Sales')).not.toBeInTheDocument()
  await search().fill('missing')
  await expect.element(page.getByText('common.tag.noTag')).toBeVisible()
  await expect.element(page.getByRole('option')).not.toBeInTheDocument()
})

it('closes only the tag popup on Escape when nested in the block selector', async () => {
  await renderWithTags(<NestedOwner />, tags)
  await page.getByRole('button', { name: 'Open block selector' }).click()
  const outer = page.getByRole('dialog', { name: 'Block selector' })
  await expect.element(outer).toBeVisible()
  await trigger().click()
  await option('Sales').click()
  const inner = page.getByRole('dialog', { name: 'common.tag.placeholder' })
  await expect.element(inner).toBeVisible()
  await expect.element(search()).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(inner).not.toBeInTheDocument()
  await expect.element(outer).toBeVisible()
  await expect.element(trigger('1 common.tag.placeholder')).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(outer).not.toBeInTheDocument()
})
