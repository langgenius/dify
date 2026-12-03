import type { DemoSourceFile } from '../demo'
import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { CodeBlock } from '../code-block'
import { CopyToastProvider } from '../copy-button'
import { Demo, DemoPreview, DemoSource } from '../demo'

function sourceFile(name: string, lineCount: number): DemoSourceFile & { text: string } {
  const lines = Array.from({ length: lineCount }, (_, index) => `// ${name} line ${index + 1}`)
  return {
    name,
    lines: lineCount,
    text: lines.join('\n'),
    code: (
      <CodeBlock data-language="tsx">
        <code>
          {lines.map((line, index) => (
            <span key={index} className="line">
              {line}
              {index < lines.length - 1 && '\n'}
            </span>
          ))}
        </code>
      </CodeBlock>
    ),
  }
}

function renderDemo(
  files: DemoSourceFile[],
  preview: React.ReactNode = <button type="button">Preview</button>,
) {
  return render(
    <TooltipProvider>
      <CopyToastProvider>
        <Demo>
          <DemoPreview>{preview}</DemoPreview>
          <DemoSource files={files} />
        </Demo>
      </CopyToastProvider>
    </TooltipProvider>,
  )
}

function Broken(): React.ReactNode {
  throw new Error('boom')
}

describe('Demo', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('keeps collapsed code out of the tab order until Show code expands it', async () => {
    const screen = await renderDemo([sourceFile('long.tsx', 20)])
    const code = screen.getByRole('group', { name: 'long.tsx' })

    await userEvent.click(screen.getByRole('button', { name: 'Preview' }))
    await userEvent.tab()
    await expect.element(screen.getByRole('button', { name: 'Copy code' })).toHaveFocus()
    await userEvent.tab()
    await expect.element(screen.getByRole('button', { name: 'Show code' })).toHaveFocus()

    await userEvent.keyboard('{Enter}')
    await expect
      .element(screen.getByRole('button', { name: 'Hide code' }))
      .toHaveAttribute('aria-expanded', 'true')
    expect(code.element().closest('[inert]')).toBeNull()
  })

  it('leaves short code expanded without a toggle', async () => {
    const screen = await renderDemo([sourceFile('short.tsx', 3)])

    await expect.element(screen.getByRole('group', { name: 'short.tsx' })).toBeVisible()
    expect(screen.container.querySelector('[inert]')).toBeNull()
    await expect.element(screen.getByRole('button', { name: 'Show code' })).not.toBeInTheDocument()
  })

  it('expands the code when switching files and copies the whole active file', async () => {
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    const hero = sourceFile('hero.tsx', 20)
    const data = sourceFile('data.ts', 20)
    const screen = await renderDemo([hero, data])

    await userEvent.click(screen.getByRole('button', { name: 'Copy code' }))
    expect(writeText).toHaveBeenLastCalledWith(hero.text)

    await userEvent.click(screen.getByRole('tab', { name: 'data.ts' }))
    await expect.element(screen.getByRole('button', { name: 'Hide code' })).toBeVisible()
    await expect.element(screen.getByRole('group', { name: 'data.ts' })).toBeVisible()

    await userEvent.click(screen.getByRole('button', { name: 'Copy code' }))
    expect(writeText).toHaveBeenLastCalledWith(data.text)
  })

  it('places the horizontal scrollbar below the Hide code button when expanded code overflows', async () => {
    const longLines = Array.from(
      { length: 12 },
      (_, index) => `const line${index + 1} = '${'overflowing '.repeat(12)}'`,
    )
    const file: DemoSourceFile = {
      name: 'wide.tsx',
      lines: longLines.length,
      code: (
        <CodeBlock data-language="tsx">
          <code>
            {longLines.map((line, index) => (
              <span key={line} className="line">
                {line}
                {index < longLines.length - 1 && '\n'}
              </span>
            ))}
          </code>
        </CodeBlock>
      ),
    }

    const screen = await render(
      <TooltipProvider>
        <CopyToastProvider>
          <div className="w-80">
            <Demo>
              <DemoPreview>
                <button type="button">Preview</button>
              </DemoPreview>
              <DemoSource files={[file]} />
            </Demo>
          </div>
        </CopyToastProvider>
      </TooltipProvider>,
    )

    await userEvent.click(screen.getByRole('button', { name: 'Show code' }))
    const hideButton = screen.getByRole('button', { name: 'Hide code' })
    await expect.element(hideButton).toBeVisible()

    let scrollbar: Element | null = null
    await expect
      .poll(() => {
        scrollbar = screen.container.querySelector('[data-orientation="horizontal"]')
        return scrollbar !== null
      })
      .toBe(true)

    const buttonRect = hideButton.element().getBoundingClientRect()
    const scrollbarRect = scrollbar!.getBoundingClientRect()
    expect(scrollbarRect.top).toBeGreaterThanOrEqual(buttonRect.bottom)
  })

  it('marks the preview and contains a demo that throws', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const screen = await renderDemo([sourceFile('broken.tsx', 3)], <Broken />)

    await expect.element(screen.getByText('This demo failed to render.')).toBeVisible()
    await expect.element(screen.getByText('boom')).toBeVisible()
    expect(screen.container.querySelector('[data-docs-demo]')).not.toBeNull()
    await expect.element(screen.getByRole('group', { name: 'broken.tsx' })).toBeVisible()
  })

  it('centers narrow previews on both axes and aligns overflowing previews to the start edge', async () => {
    const narrow = await render(
      <div className="w-150">
        <Demo>
          <DemoPreview>
            <div data-testid="narrow" className="h-12 w-40 shrink-0" />
          </DemoPreview>
        </Demo>
      </div>,
    )
    const narrowPreview = narrow.container.querySelector<HTMLElement>('[data-docs-demo]')!
    const narrowChild = narrow.getByTestId('narrow').element()
    const narrowPreviewRect = narrowPreview.getBoundingClientRect()
    const narrowChildRect = narrowChild.getBoundingClientRect()
    expect(
      Math.abs(
        narrowChildRect.left -
          narrowPreviewRect.left -
          (narrowPreviewRect.right - narrowChildRect.right),
      ),
    ).toBeLessThanOrEqual(1)
    expect(
      Math.abs(
        narrowChildRect.top -
          narrowPreviewRect.top -
          (narrowPreviewRect.bottom - narrowChildRect.bottom),
      ),
    ).toBeLessThanOrEqual(1)
    await narrow.unmount()

    const wide = await render(
      <div className="w-72">
        <Demo>
          <DemoPreview>
            <div data-testid="wide" className="h-12 w-120 shrink-0" />
          </DemoPreview>
        </Demo>
      </div>,
    )
    const widePreview = wide.container.querySelector<HTMLElement>('[data-docs-demo]')!
    const wideChild = wide.getByTestId('wide').element()
    expect(widePreview.scrollWidth).toBeGreaterThan(widePreview.clientWidth)
    expect(wideChild.getBoundingClientRect().left).toBeGreaterThanOrEqual(
      widePreview.getBoundingClientRect().left,
    )
  })
})
