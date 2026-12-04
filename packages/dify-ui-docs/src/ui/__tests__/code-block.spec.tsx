import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { CodeBlock } from '../code-block'
import { CopyToastProvider } from '../copy-button'

const longLine = `const message = '${'overflowing '.repeat(12)}'`
const source = `import { Button } from '@langgenius/dify-ui/button'\n${longLine}`

function renderCodeBlock(code: string, width = 'w-80') {
  return render(
    <TooltipProvider>
      <CopyToastProvider>
        <div className={width}>
          <CodeBlock data-language="tsx">
            <code>
              {code.split('\n').map((line, index, lines) => (
                <span key={index} className="line">
                  {line}
                  {index < lines.length - 1 && '\n'}
                </span>
              ))}
            </code>
          </CodeBlock>
        </div>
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
    const viewportElement = viewport.element()
    expect(getComputedStyle(viewportElement).outlineStyle).toBe('none')
    const scrollArea = viewportElement.closest('[data-dify-scroll-area]')
    expect(scrollArea).not.toBeNull()
    expect(getComputedStyle(scrollArea!, '::after').borderTopWidth).toBe('2px')

    await userEvent.keyboard('{ArrowRight}{ArrowRight}{ArrowRight}')
    await expect.poll(() => viewport.element().scrollLeft).toBeGreaterThan(0)
  })

  it('keeps code that fits out of the tab order', async () => {
    const screen = await renderCodeBlock('const a = 1', 'w-160')
    const viewport = screen.getByRole('group', { name: 'tsx' })

    await expect.element(viewport).toHaveAttribute('tabindex', '-1')
    await userEvent.tab()
    await userEvent.tab()
    await expect.element(viewport).not.toHaveFocus()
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

    expect(writeText).toHaveBeenCalledWith(source)
    await expect.element(page.getByText('Copied')).toBeVisible()
  })
})
