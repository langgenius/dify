import type { ComponentProps } from 'react'
import {
  Popover,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { PluginTagsFilter } from '..'
import { PluginSearchInput } from '../../plugin-search-input'

type Variant = NonNullable<ComponentProps<typeof PluginTagsFilter>['variant']>

function TagsExample({ initialValue, variant }: { initialValue: string[]; variant: Variant }) {
  const [tags, setTags] = useState(initialValue)
  return (
    <>
      <PluginTagsFilter value={tags} onValueChange={setTags} variant={variant} />
      <output aria-label="Selected tags">{JSON.stringify(tags)}</output>
    </>
  )
}

const trigger = (name: string) => page.getByRole('combobox', { name, exact: true })
const search = () => page.getByRole('combobox', { name: 'pluginTags.searchTags' })
const option = (tag: string) => page.getByRole('option', { name: `pluginTags.tags.${tag}` })
const clear = () => page.getByRole('button', { name: /^pluginTags\.clearSelectedTags/ })
const selected = () => page.getByRole('status', { name: 'Selected tags' })

it.each<{ variant: Variant; emptyName: string }>([
  { variant: 'compact', emptyName: 'common.tag.tags' },
  { variant: 'labeled', emptyName: 'pluginTags.allTags' },
])(
  'names the $variant trigger by its visible summary and returns focus to it after clearing',
  async ({ variant, emptyName }) => {
    await render(<TagsExample initialValue={['agent', 'rag', 'search']} variant={variant} />)
    const selectedTrigger = trigger('pluginTags.tags.agent, pluginTags.tags.rag +1 common.tag.tags')
    await expect
      .element(selectedTrigger)
      .toHaveTextContent('pluginTags.tags.agent, pluginTags.tags.rag+1')
    await userEvent.tab()
    await expect.element(selectedTrigger).toHaveFocus()
    await userEvent.tab()
    await expect.element(clear()).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    await expect.element(clear()).not.toBeInTheDocument()
    await expect.element(selected()).toHaveTextContent('[]')
    await expect.element(trigger(emptyName)).toHaveFocus()
    await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  },
)

it('shows the empty state when no plugin tag matches', async () => {
  await render(<TagsExample initialValue={[]} variant="compact" />)
  await trigger('common.tag.tags').click()
  await search().fill('missing')
  await expect.element(page.getByText('common.tag.noTag')).toBeVisible()
  await expect.element(page.getByRole('option')).not.toBeInTheDocument()
})

// Mirrors the tool pickers: the filter sits in the plugin search input group inside an overlay.
function NestedExample() {
  const [query, setQuery] = useState('')
  const [tags, setTags] = useState<string[]>([])
  return (
    <Popover defaultOpen>
      <PopoverTrigger>Open picker</PopoverTrigger>
      <PopoverPortal>
        <PopoverPositioner>
          <PopoverPopup aria-label="Plugin picker">
            <PluginSearchInput
              value={query}
              onValueChange={setQuery}
              tags={tags}
              onTagsChange={setTags}
              placeholder="Search plugins"
            />
          </PopoverPopup>
        </PopoverPositioner>
      </PopoverPortal>
    </Popover>
  )
}

it('keeps focus in the tag popup inside a search input group and closes only it on Escape', async () => {
  await render(<NestedExample />)
  const picker = page.getByRole('dialog', { name: 'Plugin picker' })
  await expect.element(picker).toBeVisible()
  await trigger('common.tag.tags').click()
  await expect.element(search()).toHaveFocus()
  await option('agent').click()
  await search().fill('missing')
  await page.getByText('common.tag.noTag').click()
  await expect.element(search()).toHaveFocus()
  await expect.element(page.getByRole('searchbox', { name: 'Search plugins' })).not.toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  await expect.element(picker).toBeVisible()
  await expect.element(trigger('pluginTags.tags.agent common.tag.tags')).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker).not.toBeInTheDocument()
})
