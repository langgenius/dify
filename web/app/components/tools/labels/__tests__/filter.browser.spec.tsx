import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import LabelFilter from '../filter'

const EMPTY_LABELS: string[] = []

function Labels({ initial = EMPTY_LABELS }: { initial?: string[] }) {
  const [value, setValue] = useState<string[]>(initial)
  return <LabelFilter value={value} onChange={setValue} />
}

const trigger = (name = 'common.tag.tags') => page.getByRole('combobox', { name, exact: true })
const search = () => page.getByRole('searchbox', { name: 'common.operation.search' })
const option = (name: string) => page.getByRole('option', { name, exact: true })
const clear = () => page.getByRole('button', { name: 'common.operation.clear', exact: true })

it('toggles labels as selected options and names the trigger by its summary and purpose', async () => {
  await render(<Labels />)
  await trigger().click()
  await expect.element(option('pluginTags.tags.agent')).toHaveAttribute('aria-selected', 'false')
  await option('pluginTags.tags.agent').click()
  await option('pluginTags.tags.rag').click()
  await expect.element(option('pluginTags.tags.agent')).toHaveAttribute('aria-selected', 'true')
  await expect.element(option('pluginTags.tags.rag')).toHaveAttribute('aria-selected', 'true')
  await expect
    .element(trigger('pluginTags.tags.agent +1 common.tag.tags'))
    .toHaveTextContent('pluginTags.tags.agent+1')
  await option('pluginTags.tags.agent').click()
  await expect.element(option('pluginTags.tags.agent')).toHaveAttribute('aria-selected', 'false')
  await expect
    .element(trigger('pluginTags.tags.rag common.tag.tags'))
    .toHaveTextContent('pluginTags.tags.rag')
})

it('closes on Escape, resets the filter query, and returns focus to the trigger', async () => {
  await render(<Labels initial={['rag']} />)
  await trigger('pluginTags.tags.rag common.tag.tags').click()
  await expect.element(search()).toHaveFocus()
  await search().fill('missing')
  await expect.element(page.getByText('common.tag.noTag')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  await expect.element(trigger('pluginTags.tags.rag common.tag.tags')).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(search()).toHaveValue('')
  await expect.element(option('pluginTags.tags.rag')).toHaveAttribute('aria-selected', 'true')
})

it('clears the selection from outside the popup and returns focus to the trigger', async () => {
  await render(<Labels initial={['agent', 'rag']} />)
  await expect.element(trigger('pluginTags.tags.agent +1 common.tag.tags')).not.toHaveFocus()
  await clear().click()
  await expect.element(trigger()).toHaveTextContent('common.tag.tags')
  await expect.element(trigger()).toHaveFocus()
  await expect.element(clear()).not.toBeInTheDocument()
})

it('matches the displayed label case-insensitively, reports no matches, and selects with the keyboard', async () => {
  await render(<Labels />)
  await trigger().click()
  await search().fill('Tags.RAG')
  await expect.element(option('pluginTags.tags.rag')).toBeVisible()
  await expect.element(option('pluginTags.tags.agent')).not.toBeInTheDocument()
  await search().fill('missing')
  await expect.element(page.getByText('common.tag.noTag')).toBeVisible()
  await expect.element(page.getByRole('option')).not.toBeInTheDocument()
  await search().fill('Tags.RAG')
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(option('pluginTags.tags.rag')).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  await expect.element(trigger('pluginTags.tags.rag common.tag.tags')).toBeVisible()
})
