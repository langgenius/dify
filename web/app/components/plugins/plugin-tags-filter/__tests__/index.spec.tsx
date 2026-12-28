import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { PluginTagsFilter } from '..'

const { mockTranslate } = vi.hoisted(() => ({
  mockTranslate: vi.fn((key: string, options?: { ns?: string }) =>
    options?.ns ? `${options.ns}.${key}` : key,
  ),
}))

vi.mock('#i18n', async () => {
  const { withSelectorKey } = await import('@/test/i18n-mock')
  return {
    useTranslation: () => ({
      t: withSelectorKey(mockTranslate),
    }),
  }
})

vi.mock('@/app/components/plugins/hooks', () => ({
  useTags: () => ({
    tags: [
      { name: 'agent', label: 'Agent' },
      { name: 'rag', label: 'RAG' },
      { name: 'search', label: 'Search' },
    ],
    tagsMap: {
      agent: { name: 'agent', label: 'Agent' },
      rag: { name: 'rag', label: 'RAG' },
      search: { name: 'search', label: 'Search' },
    },
  }),
}))

describe('PluginTagsFilter', () => {
  const ensurePopupOpen = async (user: ReturnType<typeof userEvent.setup>) => {
    if (!screen.queryByRole('searchbox', { name: 'pluginTags.searchTags' }))
      await user.click(screen.getByRole('combobox', { name: 'pluginTags.allTags' }))

    return screen.getByRole('searchbox', { name: 'pluginTags.searchTags' })
  }

  beforeEach(() => {
    vi.clearAllMocks()
    mockTranslate.mockImplementation((key: string, options?: { ns?: string }) =>
      options?.ns ? `${options.ns}.${key}` : key,
    )
  })

  it('filters tag options by search text', async () => {
    const user = userEvent.setup()
    render(<PluginTagsFilter value={[]} onValueChange={vi.fn()} />)
    const search = await ensurePopupOpen(user)

    expect(screen.getByRole('option', { name: 'Agent' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'RAG' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Search' })).toBeInTheDocument()

    await user.type(search, 'ra')

    expect(screen.queryByRole('option', { name: 'Agent' })).not.toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'RAG' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Search' })).not.toBeInTheDocument()

    await user.keyboard('{Escape}')
    expect(
      screen.queryByRole('searchbox', { name: 'pluginTags.searchTags' }),
    ).not.toBeInTheDocument()

    const reopenedSearch = await ensurePopupOpen(user)
    expect(reopenedSearch).toHaveValue('')
    expect(screen.getByRole('option', { name: 'Agent' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'RAG' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Search' })).toBeInTheDocument()
  })

  it('adds and removes selected tags when options are clicked', async () => {
    const user = userEvent.setup()
    const onTagsChange = vi.fn()
    const { rerender } = render(<PluginTagsFilter value={['agent']} onValueChange={onTagsChange} />)

    await user.click(screen.getByRole('combobox', { name: 'Agent' }))
    await user.click(screen.getByRole('option', { name: 'Agent' }))
    expect(onTagsChange).toHaveBeenCalledWith([], expect.anything())

    rerender(<PluginTagsFilter value={['agent']} onValueChange={onTagsChange} />)
    await user.click(screen.getByRole('option', { name: 'RAG' }))
    expect(onTagsChange).toHaveBeenCalledWith(['agent', 'rag'], expect.anything())
  })

  it('renders selected tag labels and overflow count', () => {
    render(<PluginTagsFilter value={['agent', 'rag', 'search']} onValueChange={vi.fn()} />)

    expect(screen.getByText('Agent,RAG')).toBeInTheDocument()
    expect(screen.getByText('+1')).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Agent, RAG, Search' })).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /^pluginTags\.clearSelectedTags/ }),
    ).toBeInTheDocument()
  })

  it('keeps clear as a separate action from the select trigger', async () => {
    const user = userEvent.setup()
    function Harness() {
      const [tags, setTags] = useState(['agent'])
      return <PluginTagsFilter value={tags} onValueChange={setTags} />
    }

    render(<Harness />)

    const trigger = screen.getByRole('combobox', { name: 'Agent' })
    const clearButton = screen.getByRole('button', { name: /^pluginTags\.clearSelectedTags/ })

    expect(trigger).not.toContainElement(clearButton)
    trigger.focus()
    await user.tab()
    expect(clearButton).toHaveFocus()

    await user.keyboard('{Enter}')

    expect(
      screen.queryByRole('button', { name: /^pluginTags\.clearSelectedTags/ }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'pluginTags.allTags' })).toHaveFocus()
  })
})
