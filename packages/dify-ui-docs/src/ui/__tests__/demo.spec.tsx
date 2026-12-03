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

  it('marks the preview and contains a demo that throws', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const screen = await renderDemo([sourceFile('broken.tsx', 3)], <Broken />)

    await expect.element(screen.getByText('This demo failed to render.')).toBeVisible()
    await expect.element(screen.getByText('boom')).toBeVisible()
    expect(screen.container.querySelector('[data-docs-demo]')).not.toBeNull()
    await expect.element(screen.getByRole('group', { name: 'broken.tsx' })).toBeVisible()
  })
})
