import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { CopyButton, CopyToastProvider } from '../copy-button'

function renderCopyButton(text: string | (() => Promise<string>)) {
  return render(
    <TooltipProvider>
      <CopyToastProvider>
        <CopyButton text={text} aria-label="Copy code" />
      </CopyToastProvider>
    </TooltipProvider>,
  )
}

describe('CopyButton', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('copies the text, keeps its name and announces the result in an anchored toast', async () => {
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    const screen = await renderCopyButton(() => Promise.resolve('const a = 1'))
    const button = screen.getByRole('button', { name: 'Copy code' })

    await userEvent.tab()
    await expect.element(button).toHaveFocus()
    await userEvent.keyboard('{Enter}')

    await expect.element(page.getByText('Copied')).toBeVisible()
    expect(writeText).toHaveBeenCalledWith('const a = 1')
    await expect.element(button).toHaveAccessibleName('Copy code')
    await expect.element(button).toHaveFocus()
  })

  it('reports a failed copy instead of claiming success', async () => {
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'))
    const screen = await renderCopyButton('text')
    const button = screen.getByRole('button', { name: 'Copy code' })

    await userEvent.click(button)

    await expect.element(page.getByText('Copy failed')).toBeVisible()
    await expect.element(page.getByText('Copied')).not.toBeInTheDocument()
  })
})
