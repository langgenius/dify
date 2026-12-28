import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import LabelSelector from '../selector'

function Labels() {
  const [value, setValue] = useState<string[]>([])
  return (
    <div className="w-90">
      <LabelSelector label="Tags" value={value} onChange={setValue} />
    </div>
  )
}

const placeholder = 'tools.createTool.toolInput.labelPlaceholder'
const trigger = () => page.getByRole('combobox', { name: 'Tags', exact: true })
const search = () => page.getByRole('searchbox', { name: 'common.operation.search' })
const option = (name: string) => page.getByRole('option', { name, exact: true })

it('associates the visible label, toggles labels as selected options, and lists them on the trigger', async () => {
  await render(<Labels />)
  await expect.element(trigger()).toHaveTextContent(placeholder)
  await page.getByText('Tags', { exact: true }).click()
  await expect.element(trigger()).toHaveFocus()
  await trigger().click()
  await option('pluginTags.tags.agent').click()
  await option('pluginTags.tags.rag').click()
  await expect.element(trigger()).toHaveTextContent('pluginTags.tags.agent, pluginTags.tags.rag')
  await option('pluginTags.tags.agent').click()
  await expect.element(option('pluginTags.tags.agent')).toHaveAttribute('aria-selected', 'false')
  await expect.element(option('pluginTags.tags.rag')).toHaveAttribute('aria-selected', 'true')
  await expect.element(trigger()).toHaveTextContent('pluginTags.tags.rag')
})

it('closes on Escape, resets the filter query, and returns focus to the trigger', async () => {
  await render(<Labels />)
  await trigger().click()
  await expect.element(search()).toHaveFocus()
  await search().fill('missing')
  await expect.element(page.getByText('common.tag.noTag')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  await expect.element(trigger()).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(search()).toHaveValue('')
  await expect.element(option('pluginTags.tags.agent')).toBeVisible()
})

it('matches the displayed label case-insensitively without waiting and reports no matches', async () => {
  await render(<Labels />)
  await trigger().click()
  await search().fill('Tags.RAG')
  await expect.element(option('pluginTags.tags.agent'), { timeout: 200 }).not.toBeInTheDocument()
  await expect.element(option('pluginTags.tags.rag')).toBeVisible()
  await search().fill('missing')
  await expect.element(page.getByText('common.tag.noTag')).toBeVisible()
  await expect.element(page.getByRole('option')).not.toBeInTheDocument()
})

it('fills the field row and opens a popup as wide as the trigger', async () => {
  await render(<Labels />)
  await trigger().click()
  const triggerWidth = trigger().element().getBoundingClientRect().width
  expect(triggerWidth).toBe(360)
  await expect
    .poll(() => page.getByRole('dialog', { name: 'Tags' }).element().getBoundingClientRect().width)
    .toBe(triggerWidth)
})
