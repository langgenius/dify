import { codeToTokens } from '@pierre/highlights'
import { render } from '@testing-library/react'
import { highlightCode } from '../code-highlight'

// Spy on the real tokenizer so tests can assert that plain-text and unsupported
// fences never reach the WebAssembly lexers.
vi.mock('@pierre/highlights', { spy: true })

const mockCodeToTokens = vi.mocked(codeToTokens)

const renderCode = async (options: Parameters<typeof highlightCode>[0]) =>
  render(await highlightCode(options)).container

describe('README code highlighting', () => {
  beforeEach(() => {
    mockCodeToTokens.mockClear()
  })

  it.each(['github-light', 'github-dark'] as const)('highlights dotenv with %s', async (theme) => {
    const code = 'OPENAI_API_KEY=your-api-key\n# OPENAI_ORGANIZATION=org-id'
    const container = await renderCode({ code, language: 'dotenv', theme })

    expect(container.textContent).toBe(code)
    expect(container.querySelector('span[style*="color"]')).toBeInTheDocument()
    expect(mockCodeToTokens).toHaveBeenCalledTimes(1)
    expect(mockCodeToTokens.mock.calls[0]![1]).toMatchObject({ lang: 'bash' })
  })

  it('renders unsupported languages as readable plain text', async () => {
    const code = '<custom>example</custom>'
    const container = await renderCode({
      code,
      language: 'unknown-readme-language',
      theme: 'github-light',
    })

    expect(container.textContent).toBe(code)
    expect(container.querySelector('custom')).toBeNull()
    expect(mockCodeToTokens).not.toHaveBeenCalled()
  })

  it.each(['', '   ', 'text', 'TXT'])(
    'renders the plain language %j without tokenizing',
    async (language) => {
      const code = 'plain line one\nplain line two'
      const container = await renderCode({ code, language, theme: 'github-light' })

      expect(container.textContent).toBe(code)
      expect(mockCodeToTokens).not.toHaveBeenCalled()
    },
  )

  it.each(['\n', '\r\n'])(
    'preserves indentation and blank lines with %j line endings',
    async (lineEnding) => {
      const lines = ['', '  <custom>example</custom>', '', '\tindented', '']
      const container = await renderCode({
        code: lines.join(lineEnding),
        language: 'text',
        theme: 'github-light',
      })

      expect(container.querySelector('code')?.textContent).toBe(lines.join('\n'))
      expect(container.querySelectorAll('.line')).toHaveLength(lines.length)
      expect(container.querySelector('custom')).toBeNull()
    },
  )

  it.each(['\n', '\r\n'])(
    'renders one line element per highlighted line with %j line endings',
    async (lineEnding) => {
      const lines = ['const a = 1', '', '  const b = a']
      const container = await renderCode({
        code: lines.join(lineEnding),
        language: 'ts',
        theme: 'github-dark',
      })

      expect(container.querySelector('code')?.textContent).toBe(lines.join('\n'))
      expect(container.querySelectorAll('.line')).toHaveLength(lines.length)
    },
  )

  it.each(['text', 'html'])('shows HTML-sensitive characters literally in %s', async (language) => {
    const code = '<div class="x">&amp; a < b && b > c</div>'
    const container = await renderCode({ code, language, theme: 'github-light' })

    expect(container.textContent).toBe(code)
    expect(container.querySelector('div')).toBeNull()
  })

  it.each(['js', 'Python', 'go'])('highlights the bundled language %s', async (language) => {
    const container = await renderCode({
      code: 'const count = 1',
      language,
      theme: 'github-light',
    })

    expect(container.textContent).toBe('const count = 1')
    expect(container.querySelector('span[style*="color"]')).toBeInTheDocument()
    expect(mockCodeToTokens).toHaveBeenCalledTimes(1)
  })
})
