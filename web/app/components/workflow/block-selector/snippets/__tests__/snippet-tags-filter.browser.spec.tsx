import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { renderWithTags } from '@/test/tag-management'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import SnippetTagsFilter from '../snippet-tags-filter'

const renderFilter = async (initialValue: string[] = []) => {
  const onChange = vi.fn()
  function BlockSelector() {
    const [value, setValue] = useState(initialValue)
    return (
      <Popover>
        <PopoverTrigger>Add node</PopoverTrigger>
        <PopoverContent aria-label="Block selector">
          <SnippetTagsFilter
            value={value}
            onChange={(nextValue) => {
              onChange(nextValue)
              setValue(nextValue)
            }}
          />
        </PopoverContent>
      </Popover>
    )
  }
  await renderWithTags(<BlockSelector />, [
    { id: 'tag-1', name: 'Sales', type: 'snippet', binding_count: '' },
    { id: 'tag-2', name: 'Support', type: 'snippet', binding_count: '' },
  ])
  return onChange
}

const selected = (count: number) =>
  `common.tag.placeholder common.dynamicSelect.selected:{"count":${count}}`
const trigger = (name = 'common.tag.placeholder') => page.getByRole('combobox', { name })
const search = () => page.getByRole('searchbox', { name: 'pluginTags.searchTags' })
const option = (name: string) => page.getByRole('option', { name })
const blockSelector = () => page.getByRole('dialog', { name: 'Block selector' })

const openFilter = async (name?: string) => {
  await page.getByRole('button', { name: 'Add node' }).click()
  await trigger(name).click()
  await expect.element(search()).toHaveFocus()
}

beforeEach(() => {
  onTestFinished(guardUnexpectedFetch())
})

it('toggles tags without closing the block selector and shows the selected count', async () => {
  const onChange = await renderFilter(['tag-1'])
  await openFilter(selected(1))
  await expect.element(option('Sales')).toHaveAttribute('aria-selected', 'true')

  await option('Support').click()

  await expect.element(trigger(selected(2))).toHaveTextContent('2')
  expect(onChange).toHaveBeenLastCalledWith(['tag-1', 'tag-2'])
  await option('Sales').click()
  await expect.element(trigger(selected(1))).toHaveTextContent('1')
  expect(onChange).toHaveBeenLastCalledWith(['tag-2'])
  await expect.element(blockSelector()).toBeVisible()
})

it('keeps selected tags that are not in the loaded list', async () => {
  const onChange = await renderFilter(['missing-tag'])
  await openFilter(selected(1))

  await option('Sales').click()

  await expect.element(trigger(selected(2))).toBeVisible()
  expect(onChange).toHaveBeenLastCalledWith(['missing-tag', 'tag-1'])
})

it('searches tag names case-insensitively and selects the match with the keyboard', async () => {
  const onChange = await renderFilter()
  await openFilter()

  await search().fill('missing')
  await expect.element(page.getByText('common.tag.noTag')).toBeVisible()
  await search().fill('SUP')
  await expect.element(option('Support')).toBeVisible()
  await expect.element(option('Sales')).not.toBeInTheDocument()

  await userEvent.keyboard('{ArrowDown}')
  await expect.element(option('Support')).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')

  await expect.element(trigger(selected(1))).toBeVisible()
  expect(onChange).toHaveBeenLastCalledWith(['tag-2'])
})

it('closes only the filter on Escape and resets its search', async () => {
  await renderFilter()
  await openFilter()
  await search().fill('sup')
  await expect.element(option('Sales')).not.toBeInTheDocument()

  await userEvent.keyboard('{Escape}')

  await expect.element(search()).not.toBeInTheDocument()
  await expect.element(blockSelector()).toBeVisible()
  await expect.element(trigger()).toHaveFocus()
  await trigger().click()
  await expect.element(search()).toHaveValue('')
  await expect.element(option('Sales')).toBeVisible()
})
