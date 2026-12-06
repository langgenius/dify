import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef, useState } from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { PluginSearchInput } from '..'

function SearchHarness() {
  const [value, setValue] = useState('agent')
  const [tags, setTags] = useState(['rag'])
  return (
    <PluginSearchInput
      value={value}
      onValueChange={setValue}
      tags={tags}
      onTagsChange={setTags}
      placeholder="Search plugins"
    />
  )
}

describe('PluginSearchInput', () => {
  it('clears search with Escape without clearing tags, and keeps the clear button out of the tab order', async () => {
    const user = userEvent.setup()
    render(<SearchHarness />)
    const input = screen.getByRole('searchbox', { name: 'Search plugins' })
    await user.click(input)
    await user.tab()
    expect(
      screen.getByRole('combobox', { name: 'pluginTags.tags.rag common.tag.tags' }),
    ).toHaveFocus()
    await user.click(input)
    await user.keyboard('{Escape}')
    expect(input).toHaveValue('')
    expect(input).toHaveFocus()
    expect(screen.queryByRole('button', { name: /^plugin\.clearSearch/ })).not.toBeInTheDocument()
    expect(
      screen.getByRole('combobox', { name: 'pluginTags.tags.rag common.tag.tags' }),
    ).toBeInTheDocument()
  })

  it('keeps tag selection, popup search and tag clearing independent of the main input', async () => {
    const user = userEvent.setup()
    render(<SearchHarness />)
    const input = screen.getByRole('searchbox', { name: 'Search plugins' })
    const trigger = screen.getByRole('combobox', { name: 'pluginTags.tags.rag common.tag.tags' })
    await user.click(trigger)
    const tagSearch = await screen.findByRole('combobox', { name: 'pluginTags.searchTags' })
    await user.type(tagSearch, 'agent')
    expect(tagSearch).toHaveFocus()
    await user.click(screen.getByRole('option', { name: 'pluginTags.tags.agent' }))
    await user.keyboard('{Escape}')
    expect(trigger).toHaveFocus()
    expect(input).toHaveValue('agent')
    await user.tab()
    expect(screen.getByRole('button', { name: /^pluginTags\.clearSelectedTags/ })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('combobox', { name: 'common.tag.tags' })).toHaveFocus()
    expect(input).toHaveValue('agent')
    expect(
      screen.queryByRole('combobox', { name: 'pluginTags.searchTags' }),
    ).not.toBeInTheDocument()
  })

  it('commits composed text once and exposes the native input for picker focus', () => {
    const onValueChange = vi.fn()
    const ref = createRef<HTMLInputElement>()
    render(
      <PluginSearchInput
        ref={ref}
        value=""
        onValueChange={onValueChange}
        tags={[]}
        onTagsChange={vi.fn()}
        placeholder="Search plugins"
      />,
    )
    const input = screen.getByRole('searchbox', { name: 'Search plugins' })
    expect(ref.current).toBe(input)
    fireEvent.compositionStart(input)
    fireEvent.change(input, { target: { value: '搜索' } })
    expect(input).toHaveValue('搜索')
    expect(onValueChange).not.toHaveBeenCalled()
    fireEvent.compositionEnd(input)
    fireEvent.change(input, { target: { value: '搜索' } })
    expect(onValueChange).toHaveBeenCalledExactlyOnceWith('搜索')
  })
})
