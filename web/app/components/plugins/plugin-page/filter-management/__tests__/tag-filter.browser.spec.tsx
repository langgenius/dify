import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import TagFilter from '../tag-filter'

// boundary: Use the shipped Simplified Chinese copy so tag labels differ from their keys.
vi.mock('react-i18next', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-i18next')>()
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: pluginTagsCopy } = await import('@/i18n/locales/zh-Hans/plugin-tags.json')
  const { default: commonCopy } = await import('@/i18n/locales/zh-Hans/common.json')
  const translations = Object.fromEntries(
    Object.entries({ pluginTags: pluginTagsCopy, common: commonCopy }).flatMap(
      ([namespace, copy]) =>
        Object.entries(copy).map(([key, value]) => [`${namespace}.${key}`, value]),
    ),
  )
  return { ...original, ...createReactI18nextMock(translations) }
})

function TagsExample({ initialValue = ['agent'] }: { initialValue?: string[] }) {
  const [tags, setTags] = useState(initialValue)
  return (
    <>
      <TagFilter value={tags} onChange={setTags} />
      <output aria-label="Selected tags">{JSON.stringify(tags)}</output>
    </>
  )
}

const trigger = (name: string) => page.getByRole('combobox', { name, exact: true })
const search = () => page.getByRole('searchbox', { name: '搜索标签' })
const option = (name: string) => page.getByRole('option', { name, exact: true })
const selected = () => page.getByRole('status', { name: 'Selected tags' })

beforeEach(async () => {
  await page.viewport(800, 600)
})

it('matches the typed query against the displayed tag names and applies the choice', async () => {
  await render(<TagsExample />)
  await trigger('Agent 标签').click()
  await expect.element(search()).toHaveFocus()
  await search().fill('金融')
  await expect.element(option('金融')).toBeVisible()
  await expect.element(option('Agent')).not.toBeInTheDocument()
  await option('金融').click()

  await expect.element(selected()).toHaveTextContent('["agent","finance"]')
  await expect.element(trigger('Agent, 金融 标签')).toHaveTextContent('Agent, 金融')
})

it('shows an empty message when no tag matches', async () => {
  await render(<TagsExample />)
  await trigger('Agent 标签').click()
  await search().fill('finance')
  await expect.element(page.getByText('没有标签')).toBeVisible()
  await expect.element(page.getByRole('option')).not.toBeInTheDocument()
})

it('removes the selected tag from both the picker and the caller', async () => {
  await render(<TagsExample />)
  await trigger('Agent 标签').click()
  await expect.element(option('Agent')).toHaveAttribute('aria-selected', 'true')
  await option('Agent').click()

  await expect.element(option('Agent')).toHaveAttribute('aria-selected', 'false')
  await expect.element(selected()).toHaveTextContent('[]')
  await expect.element(trigger('标签')).toBeVisible()
})

it('closes the picker with Escape and keeps focus on the trigger', async () => {
  await render(<TagsExample />)
  await trigger('Agent 标签').click()
  await expect.element(search()).toHaveFocus()
  await userEvent.keyboard('{Escape}')

  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  await expect.element(trigger('Agent 标签')).toHaveFocus()
})

it('summarizes overflow tags and returns keyboard focus after clearing them', async () => {
  await render(<TagsExample initialValue={['agent', 'rag', 'search']} />)
  await userEvent.tab()
  await expect.element(trigger('Agent, RAG +1 标签')).toHaveFocus()
  await userEvent.tab()
  const clear = page.getByRole('button', { name: '清空已选标签：Agent, RAG, 搜索' })
  await expect.element(clear).toHaveFocus()
  await userEvent.keyboard('{Enter}')

  await expect.element(clear).not.toBeInTheDocument()
  await expect.element(selected()).toHaveTextContent('[]')
  await expect.element(trigger('标签')).toHaveFocus()
})
