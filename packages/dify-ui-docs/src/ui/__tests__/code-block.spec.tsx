import type { SyntaxToken } from '../../data/syntax'
import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { CodeBlock, CodeBlockPre } from '../code-block'
import { CopyToastProvider } from '../copy-button'
import { SyntaxCode } from '../inline-code'

const longLine = `const message = '${'overflowing '.repeat(12)}'`
const source = `import { Button } from '@langgenius/dify-ui/button'\n${longLine}`

function splitCodeLines(code: string): Array<{ text: string; offset: number }> {
  let offset = 0
  return code.split('\n').map((text) => {
    const line = { text, offset }
    offset += text.length + 1
    return line
  })
}

function renderCodeBlock(code: string, width = 'w-80') {
  const lines = splitCodeLines(code)
  return render(
    <TooltipProvider>
      <CopyToastProvider>
        <div className={width}>
          <CodeBlock data-language="tsx">
            <code>
              {lines.map((line, index) => (
                <span key={line.offset} className="line">
                  {line.text}
                  {index < lines.length - 1 && '\n'}
                </span>
              ))}
            </code>
          </CodeBlock>
        </div>
        <button type="button">After code</button>
      </CopyToastProvider>
    </TooltipProvider>,
  )
}

describe('CodeBlock', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('scrolls overflowing code in a named, keyboard-focusable viewport', async () => {
    const screen = await renderCodeBlock(source)
    const viewport = screen.getByRole('group', { name: 'tsx' })

    await expect.element(viewport).toHaveAttribute('tabindex', '0')
    await userEvent.tab()
    await expect.element(screen.getByRole('button', { name: 'Copy code' })).toHaveFocus()
    await userEvent.tab()
    await expect.element(viewport).toHaveFocus()

    await userEvent.keyboard('{ArrowRight}{ArrowRight}{ArrowRight}')
    await expect.poll(() => viewport.element().scrollLeft).toBeGreaterThan(0)
  })

  it('keeps code that fits out of the tab order', async () => {
    const screen = await renderCodeBlock('const a = 1', 'w-160')
    const viewport = screen.getByRole('group', { name: 'tsx' })

    await expect.element(viewport).toHaveAttribute('tabindex', '-1')
    await userEvent.tab()
    await expect.element(screen.getByRole('button', { name: 'Copy code' })).toHaveFocus()
    await userEvent.tab()
    await expect.element(screen.getByRole('button', { name: 'After code' })).toHaveFocus()
  })

  it('selects only the code on select-all', async () => {
    const screen = await renderCodeBlock(source)
    const viewport = screen.getByRole('group', { name: 'tsx' })

    await userEvent.click(viewport)
    await userEvent.keyboard('{ControlOrMeta>}a{/ControlOrMeta}')

    expect(window.getSelection()?.toString()).toBe(source)
  })

  it('copies the full code, including the part scrolled out of view', async () => {
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    const screen = await renderCodeBlock(source)

    await userEvent.click(screen.getByRole('button', { name: 'Copy code' }))

    await expect.element(page.getByText('Copied')).toBeVisible()
    expect(writeText).toHaveBeenCalledWith(source)
  })

  it('wraps SyntaxCode lines inside CodeBlockPre and keeps tokens inline on each line', async () => {
    const tokens: SyntaxToken[] = [
      { text: 'useMergedRefs', color: 'function' },
      { text: '<', color: 'punctuation' },
      { text: 'I', color: 'type' },
      { text: '>(\n  ', color: 'punctuation' },
      { text: 'a', color: 'plain' },
      { text: ': ', color: 'punctuation' },
      { text: 'InputRef', color: 'type' },
      { text: '<', color: 'punctuation' },
      { text: 'I', color: 'type' },
      { text: '>,\n): ', color: 'punctuation' },
      { text: 'Result', color: 'type' },
      { text: '<', color: 'punctuation' },
      { text: 'I', color: 'type' },
      { text: '>\n\n', color: 'punctuation' },
      { text: 'useMergedRefs', color: 'function' },
      { text: '<', color: 'punctuation' },
      { text: 'I', color: 'type' },
      { text: '>(): ', color: 'punctuation' },
      { text: 'null', color: 'constant' },
    ]
    const expectedText = tokens.map((token) => token.text).join('')

    const screen = await render(
      <div className="w-160">
        <CodeBlockPre label="useMergedRefs call signatures">
          <SyntaxCode tokens={tokens} />
        </CodeBlockPre>
      </div>,
    )

    const pre = screen.container.querySelector('pre')!
    const code = pre.querySelector('code')!
    const lines = Array.from(code.querySelectorAll<HTMLElement>(':scope > .line'))

    expect(lines).toHaveLength(5)
    expect(code.textContent).toBe(expectedText)
    expect(getComputedStyle(code).fontSize).toBe(getComputedStyle(pre).fontSize)

    const firstLineTokens = Array.from(lines[0]!.querySelectorAll<HTMLElement>('span'))
    expect(firstLineTokens.length).toBeGreaterThan(1)
    const firstRect = firstLineTokens[0]!.getBoundingClientRect()
    const lastRect = firstLineTokens.at(-1)!.getBoundingClientRect()
    expect(Math.abs(lastRect.top - firstRect.top)).toBeLessThanOrEqual(2)
    expect(lastRect.left).toBeGreaterThanOrEqual(firstRect.right - 1)

    // Non-empty lines should be a single line tall (no extra height from trailing newline)
    const lineHeight = Number.parseFloat(getComputedStyle(pre).lineHeight)
    expect(lines[0]!.getBoundingClientRect().height).toBeCloseTo(lineHeight, 0)

    // Blank separator line between overloads retains one line height via min-h-lh
    const blankLineRect = lines[3]!.getBoundingClientRect()
    expect(blankLineRect.height).toBeCloseTo(lineHeight, 0)

    const viewport = screen.getByRole('group', { name: 'useMergedRefs call signatures' })
    await userEvent.click(viewport)
    await userEvent.keyboard('{ControlOrMeta>}a{/ControlOrMeta}')
    expect(window.getSelection()?.toString()).toBe(expectedText)
  })

  it('keeps unlined spans inline inside CodeBlockPre', async () => {
    const screen = await render(
      <div className="w-160">
        <CodeBlockPre label="unlined code">
          <code>
            <span>const</span>
            <span> </span>
            <span>x = 1</span>
          </code>
        </CodeBlockPre>
      </div>,
    )

    const spans = Array.from(screen.container.querySelectorAll<HTMLElement>('code > span'))
    const firstRect = spans[0]!.getBoundingClientRect()
    const lastRect = spans[2]!.getBoundingClientRect()

    expect(Math.abs(lastRect.top - firstRect.top)).toBeLessThanOrEqual(2)
    expect(lastRect.left).toBeGreaterThanOrEqual(firstRect.right)
  })
})
