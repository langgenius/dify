import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import LabelSelector from '../selector'

function Labels() {
  const [value, setValue] = useState<string[]>([])
  return (
    <div className="w-90">
      <div id="labels-field-label">Tags</div>
      <LabelSelector aria-labelledby="labels-field-label" value={value} onChange={setValue} />
    </div>
  )
}

const placeholder = 'tools.createTool.toolInput.labelPlaceholder'
const trigger = (selection = placeholder) =>
  page.getByRole('combobox', { name: `Tags ${selection}`, exact: true })
const search = () => page.getByRole('combobox', { name: 'common.operation.search' })
const option = (name: string) => page.getByRole('option', { name, exact: true })

it('toggles labels as selected options and lists them on the trigger', async () => {
  await render(<Labels />)
  await trigger().click()
  await option('pluginTags.tags.agent').click()
  await option('pluginTags.tags.rag').click()
  await expect.element(trigger('pluginTags.tags.agent, pluginTags.tags.rag')).toBeVisible()
  await option('pluginTags.tags.agent').click()
  await expect.element(option('pluginTags.tags.agent')).toHaveAttribute('aria-selected', 'false')
  await expect.element(option('pluginTags.tags.rag')).toHaveAttribute('aria-selected', 'true')
  await expect.element(trigger('pluginTags.tags.rag')).toHaveTextContent('pluginTags.tags.rag')
})

it('closes on Escape and returns focus to the trigger', async () => {
  await render(<Labels />)
  await trigger().click()
  await expect.element(search()).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  await expect.element(trigger()).toHaveFocus()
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

it('fills the field row and opens a list as wide as the trigger', async () => {
  await render(<Labels />)
  await trigger().click()
  const triggerWidth = trigger().element().getBoundingClientRect().width
  expect(triggerWidth).toBe(360)
  await expect
    .poll(
      () =>
        page
          .getByRole('listbox')
          .element()
          .closest('[data-dify-combobox-popup]')
          ?.getBoundingClientRect().width,
    )
    .toBe(triggerWidth)
})
