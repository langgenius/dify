import type { Tag } from '../../hooks'
import { Select } from '@langgenius/dify-ui/select'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import LabeledTrigger from '../labeled-trigger'

const tagsMap: Record<string, Tag> = {
  agent: { name: 'agent', label: 'Agent' },
  rag: { name: 'rag', label: 'RAG' },
  search: { name: 'search', label: 'Search' },
}

describe('LabeledTrigger', () => {
  it('shows selected tag labels and overflow count', () => {
    render(
      <Select<string, true> multiple>
        <LabeledTrigger
          tags={['agent', 'rag', 'search']}
          tagsMap={tagsMap}
          onTagsChange={vi.fn()}
        />
      </Select>,
    )

    expect(screen.getByText('Agent,RAG')).toBeInTheDocument()
    expect(screen.getByText('+1')).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Agent, RAG, Search' })).toBeInTheDocument()
  })

  it('clears selected tags from a separate button', async () => {
    const user = userEvent.setup()
    function Harness() {
      const [tags, setTags] = useState(['agent'])
      return (
        <Select<string, true> multiple value={tags} onValueChange={setTags}>
          <LabeledTrigger tags={tags} tagsMap={tagsMap} onTagsChange={setTags} />
        </Select>
      )
    }

    render(<Harness />)

    const trigger = screen.getByRole('combobox', { name: 'Agent' })
    const clearButton = screen.getByRole('button', { name: /^pluginTags\.clearSelectedTags/ })
    expect(trigger).not.toContainElement(clearButton)

    await user.click(clearButton)

    expect(
      screen.queryByRole('button', { name: /^pluginTags\.clearSelectedTags/ }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'pluginTags.allTags' })).toHaveFocus()
  })
})
