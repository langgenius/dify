import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

const { mockOnSend } = vi.hoisted(() => ({
  mockOnSend: vi.fn(),
}))

describe('StreamdownWrapper Markdown form field names', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.resetModules()
    document.documentElement.setAttribute(
      'data-markdown-form-field-name-extra-chars',
      '。.;；+=—()!*&（）！＊＆－',
    )
  })

  afterEach(() => {
    document.documentElement.removeAttribute('data-markdown-form-field-name-extra-chars')
  })

  it('should preserve and submit field names containing configured punctuation', async () => {
    const user = userEvent.setup()
    const [{ default: StreamdownWrapper }, { ChatContextProvider }] = await Promise.all([
      import('../streamdown-wrapper'),
      import('@/app/components/base/chat/chat/context-provider'),
    ])
    const content = `
<form data-format="json">
  <input type="text" name=营业&售后（SD） value="mixed" placeholder="mixed-width" />
  <input type="text" name=字段（）！＊＆－ value="full" placeholder="full-width" />
  <input type="text" name=field()!*&- value="half" placeholder="half-width" />
  <button>Submit</button>
</form>
`

    render(
      <ChatContextProvider onSend={mockOnSend}>
        <StreamdownWrapper latexContent={content} mode="static" />
      </ChatContextProvider>,
    )
    await act(() => vi.dynamicImportSettled())

    expect(screen.getByPlaceholderText('mixed-width')).toBeInTheDocument()
    expect(screen.getByPlaceholderText('full-width')).toBeInTheDocument()
    expect(screen.getByPlaceholderText('half-width')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Submit' }))

    await waitFor(() => {
      expect(mockOnSend).toHaveBeenCalledWith(
        '{"营业&售后（SD）":"mixed","字段（）！＊＆－":"full","field()!*&-":"half"}',
      )
    })
  })

  it('should not render Markdown punctuation after a multiline form', async () => {
    const { default: StreamdownWrapper } = await import('../streamdown-wrapper')
    const content = `<form data-format="json">
  <input
    type="checkbox"
    name="财务。.;；+=—"
    data-tip="财务"
  />
  <input
    type="checkbox"
    name="营业&售后（SD）"
    data-tip="营业&售后"
  />
  <input type="text" name="备注" />
  <input type="text" name="normal-name" placeholder="正常字段" />
  <input type="text" name="字段（）！＊＆－" value="full-width" />
  <input type="text" name="field()!*&-" value="half-width" />
  <button type="submit" data-variant="primary">提交</button>
</form>`

    render(<StreamdownWrapper latexContent={content} />)
    await act(() => vi.dynamicImportSettled())

    expect(await screen.findByRole('button', { name: '提交' })).toBeInTheDocument()
    expect(screen.queryByText('*')).not.toBeInTheDocument()
  })

  it('should pass the data-tone attribute through sanitization to the rendered submit button', async () => {
    const { default: StreamdownWrapper } = await import('../streamdown-wrapper')
    const content = `
<form data-format="json">
  <input type="hidden" name="task" value="long-running-job" />
  <button type="submit" data-variant="ghost" data-tone="destructive">Stop task</button>
</form>`

    render(<StreamdownWrapper latexContent={content} mode="static" />)

    expect(screen.getByRole('button', { name: 'Stop task' })).toHaveClass(
      'text-components-button-destructive-ghost-text',
    )
  })

  it('should keep incomplete Markdown repair enabled when no form is present', async () => {
    const { default: StreamdownWrapper } = await import('../streamdown-wrapper')

    render(<StreamdownWrapper latexContent="This is *italic" />)

    const italic = await screen.findByText('italic')
    expect(italic.tagName).toBe('EM')
  })

  it('should preserve label associations for HTML forms parsed into HAST token arrays', async () => {
    const user = userEvent.setup()
    const [{ default: StreamdownWrapper }, { ChatContextProvider }] = await Promise.all([
      import('../streamdown-wrapper'),
      import('@/app/components/base/chat/chat/context-provider'),
    ])
    const content = `
<form data-format="json">
  <label for="email">Email</label>
  <input type="email" name="email" />
  <label for="agree">Agree</label>
  <input type="checkbox" name="agree" />
  <button>Submit</button>
</form>
`

    render(
      <ChatContextProvider onSend={mockOnSend}>
        <StreamdownWrapper latexContent={content} mode="static" />
      </ChatContextProvider>,
    )
    await act(() => vi.dynamicImportSettled())

    await user.type(screen.getByLabelText('Email'), 'user@example.com')
    await user.click(screen.getByText('Agree'))
    await user.click(screen.getByRole('button', { name: 'Submit' }))

    await waitFor(() => {
      expect(mockOnSend).toHaveBeenCalledWith('{"email":"user@example.com","agree":true}')
    })
  })
})
