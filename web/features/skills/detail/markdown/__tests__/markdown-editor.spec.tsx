import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef } from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { MarkdownBodyReferencePreview, MarkdownLiveBodyEditor } from '../editor'

const markdownBody = `## Usage

\`\`\`bash
pnpm test
\`\`\`

[Guide](<references/guide.md>)`

describe('Skill markdown editor', () => {
  it('renders Markdown before entering the live editor and keeps references interactive', async () => {
    const user = userEvent.setup()
    const onOpenReference = vi.fn()
    const editorRef = createRef<HTMLDivElement>()

    render(
      <MarkdownLiveBodyEditor
        body={markdownBody}
        contentRevision={0}
        editorRef={editorRef}
        onInput={vi.fn()}
        onKeyDown={vi.fn()}
        onOpenReference={onOpenReference}
        placeholder="Write Markdown"
      />,
    )

    expect(await screen.findByRole('heading', { name: 'Usage' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('markdown-body')).toHaveTextContent('pnpm test'))
    expect(document.querySelector('[contenteditable="true"]')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Guide' }))
    expect(onOpenReference).toHaveBeenCalledWith('references/guide.md')
    expect(document.querySelector('[contenteditable="true"]')).not.toBeInTheDocument()

    await user.click(screen.getByRole('heading', { name: 'Usage' }))
    const editor = document.querySelector<HTMLElement>('[contenteditable="true"]')
    expect(editor).toBeInTheDocument()
    await waitFor(() => {
      expect(editor).toHaveFocus()
      expect(document.getSelection()?.anchorOffset).toBe(markdownBody.indexOf('Usage'))
    })
  })

  it('keeps the content of a blank editor when the window loses focus', () => {
    const editorRef = createRef<HTMLDivElement>()
    const renderEditor = (body: string) => (
      <MarkdownLiveBodyEditor
        body={body}
        contentRevision={0}
        editorRef={editorRef}
        onInput={vi.fn()}
        onKeyDown={vi.fn()}
        onOpenReference={vi.fn()}
        placeholder="Write Markdown"
      />
    )
    const { rerender } = render(renderEditor('\n'))
    const editor = screen.getByRole('textbox', { name: 'Write Markdown' })
    editor.focus()
    rerender(renderEditor('\n\n'))
    const content = editor.firstChild
    expect(content).not.toBeNull()

    // Leaving the window blurs the editor, but it stays the active element.
    fireEvent.blur(editor)

    expect(editor).toHaveFocus()
    expect(editor.firstChild).toBe(content)
  })

  it('renders read-only Markdown and opens a referenced file', async () => {
    const user = userEvent.setup()
    const onOpenReference = vi.fn()

    render(
      <MarkdownBodyReferencePreview
        body={markdownBody}
        onOpenReference={onOpenReference}
        placeholder="No content"
      />,
    )

    expect(await screen.findByRole('heading', { name: 'Usage' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('markdown-body')).toHaveTextContent('pnpm test'))

    await user.click(screen.getByRole('button', { name: 'Guide' }))
    expect(onOpenReference).toHaveBeenCalledWith('references/guide.md')
  })
})
