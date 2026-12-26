import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { TextLink } from '../index'

function RouterLink({ children, ...props }: React.ComponentProps<'a'>) {
  return (
    <a data-router="" {...props}>
      {children}
    </a>
  )
}

function RenderCompositionExample() {
  const ref = React.useRef<HTMLAnchorElement>(null)
  return (
    <div className="flex flex-col items-start gap-2">
      <TextLink ref={ref} render={<RouterLink href="#workspace" />}>
        Workspace settings
      </TextLink>
      <button type="button" onClick={() => ref.current?.focus()}>
        Focus workspace link
      </button>
    </div>
  )
}

describe('TextLink', () => {
  it('underlines links by default, clears the underline with focus outline offset, and supports hover-only mode', async () => {
    await page.viewport(480, 320)
    const screen = await render(
      <div className="flex flex-col items-start gap-4 p-4">
        <p className="system-sm-regular text-text-secondary">
          Read the <TextLink href="#guide">deployment guide</TextLink> before releasing.
        </p>
        <TextLink href="#apps" underline="hover">
          Browse apps
        </TextLink>
      </div>,
    )

    const alwaysLink = screen.getByRole('link', { name: 'deployment guide' })
    const alwaysEl = alwaysLink.element() as HTMLAnchorElement
    expect(getComputedStyle(alwaysEl).textDecorationLine).toContain('underline')
    expect(getComputedStyle(alwaysEl).outlineOffset).toBe('2px')

    await userEvent.tab()
    await expect.element(alwaysLink).toHaveFocus()
    expect(getComputedStyle(alwaysEl).outlineStyle).toBe('solid')
    expect(getComputedStyle(alwaysEl).outlineWidth).toBe('2px')

    const hoverLink = screen.getByRole('link', { name: 'Browse apps' })
    const hoverEl = hoverLink.element() as HTMLAnchorElement
    expect(getComputedStyle(hoverEl).textDecorationLine).toBe('none')
    expect(getComputedStyle(hoverEl).outlineOffset).toBe('0px')

    await hoverLink.hover()
    await expect.poll(() => getComputedStyle(hoverEl).textDecorationLine).toContain('underline')
  })

  it('hardens target="_blank" links by merging rel tokens, appends the new-tab label, and keeps the arrow on the last line', async () => {
    await page.viewport(400, 400)
    const screen = await render(
      <p style={{ width: '1px' }}>
        Read the{' '}
        <TextLink href="https://docs.dify.ai" target="_blank" rel="external">
          deployment guide
        </TextLink>
      </p>,
    )

    const link = screen.getByRole('link', { name: 'deployment guide (opens in a new tab)' })
    await expect.element(link).toHaveAttribute('rel', 'external noopener noreferrer')
    await expect.element(link).toHaveAttribute('data-external')

    const anchor = link.element() as HTMLAnchorElement
    const arrow = anchor.querySelector('[aria-hidden="true"] > span') as HTMLElement
    expect(getComputedStyle(arrow).display).toBe('inline-block')

    const range = document.createRange()
    const text = anchor.firstChild as Text
    range.setStart(text, text.length - 1)
    range.setEnd(text, text.length)
    const lastCharacter = range.getBoundingClientRect()
    const arrowBox = arrow.getBoundingClientRect()

    expect(anchor.getClientRects().length).toBeGreaterThan(1)
    expect(arrowBox.top).toBeLessThan(lastCharacter.bottom)
    expect(arrowBox.bottom).toBeGreaterThan(lastCharacter.top)
  })

  it('supports custom newTabLabel, empty newTabLabel, and independent external arrow control', async () => {
    const screen = await render(
      <div className="flex flex-col items-start gap-2">
        <TextLink
          href="https://docs.dify.ai"
          target="_blank"
          rel="NOOPENER"
          newTabLabel="(在新的标签页打开)"
        >
          使用文档
        </TextLink>
        <TextLink href="https://docs.dify.ai" target="_blank" external={false} newTabLabel="">
          Silent new tab
        </TextLink>
        <TextLink href="https://base-ui.com" external>
          Base UI
        </TextLink>
        <TextLink href="mailto:hello@example.com">Email support</TextLink>
      </div>,
    )

    const localized = screen.getByRole('link', { name: '使用文档 (在新的标签页打开)' })
    await expect.element(localized).toHaveAttribute('rel', 'NOOPENER noreferrer')
    await expect.element(localized).toHaveAttribute('data-external')

    const silentNewTab = screen.getByRole('link', { name: 'Silent new tab' })
    await expect.element(silentNewTab).toHaveAttribute('rel', 'noopener noreferrer')
    await expect.element(silentNewTab).not.toHaveAttribute('data-external')
    expect(silentNewTab.element().querySelector('[aria-hidden="true"]')).toBeNull()

    const sameTabExternal = screen.getByRole('link', { name: 'Base UI' })
    await expect.element(sameTabExternal).toHaveAttribute('data-external')
    await expect.element(sameTabExternal).not.toHaveAttribute('rel')
    expect(sameTabExternal.element().querySelector('[aria-hidden="true"]')).not.toBeNull()

    const mailto = screen.getByRole('link', { name: 'Email support' })
    await expect.element(mailto).not.toHaveAttribute('data-external')
    await expect.element(mailto).not.toHaveAttribute('rel')
    expect(mailto.element().querySelector('[aria-hidden="true"]')).toBeNull()
  })

  it('forwards props and refs when composing a router link through render', async () => {
    const screen = await render(<RenderCompositionExample />)

    await userEvent.click(screen.getByRole('button', { name: 'Focus workspace link' }))
    const link = screen.getByRole('link', { name: 'Workspace settings' })
    await expect.element(link).toHaveFocus()
    await expect.element(link).toHaveAttribute('href', '#workspace')
    await expect.element(link).toHaveAttribute('data-router')
  })

  it('keeps the external arrow unshrunk and aligned inside a truncated flex link', async () => {
    await page.viewport(400, 400)
    const screen = await render(
      <div style={{ width: '130px' }}>
        <TextLink
          href="https://docs.dify.ai"
          target="_blank"
          underline="hover"
          className="flex items-center overflow-hidden system-xs-medium"
        >
          <span className="min-w-0 truncate">How to configure Firecrawl API key</span>
        </TextLink>
      </div>,
    )

    const anchor = screen
      .getByRole('link', { name: 'How to configure Firecrawl API key (opens in a new tab)' })
      .element() as HTMLAnchorElement
    const label = anchor.querySelector('span.truncate') as HTMLElement
    const arrow = anchor.querySelector('[aria-hidden="true"] > span') as HTMLElement
    const linkBox = anchor.getBoundingClientRect()
    const labelBox = label.getBoundingClientRect()
    const arrowBox = arrow.getBoundingClientRect()
    const fontSize = Number.parseFloat(getComputedStyle(anchor).fontSize)

    expect(label.scrollWidth).toBeGreaterThan(label.clientWidth)
    expect(arrowBox.width).toBeGreaterThanOrEqual(fontSize * 0.85)
    expect(arrowBox.height).toBeGreaterThanOrEqual(fontSize * 0.85)
    expect(arrowBox.right).toBeLessThanOrEqual(linkBox.right + 1)
    expect(
      Math.abs(arrowBox.top + arrowBox.height / 2 - (labelBox.top + labelBox.height / 2)),
    ).toBeLessThanOrEqual(2)
  })

  it('mirrors the external arrow and places it at the inline end in RTL', async () => {
    await page.viewport(400, 400)
    const screen = await render(
      <div dir="rtl" className="p-4 system-sm-medium">
        <TextLink href="https://docs.dify.ai" target="_blank">
          اقرأ الدليل
        </TextLink>
      </div>,
    )

    const anchor = screen
      .getByRole('link', { name: 'اقرأ الدليل (opens in a new tab)' })
      .element() as HTMLAnchorElement
    const arrow = anchor.querySelector('[aria-hidden="true"] > span') as HTMLElement
    const range = document.createRange()
    const text = anchor.firstChild as Text
    range.setStart(text, 0)
    range.setEnd(text, text.length)
    const textBox = range.getBoundingClientRect()
    const arrowBox = arrow.getBoundingClientRect()

    expect(arrowBox.right).toBeLessThanOrEqual(textBox.left + 1)
    expect(getComputedStyle(arrow).scale).toBe('-1 1')
  })

  describe('accessibility', () => {
    it('has no axe violations across underline modes, external links, and RTL in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex flex-col gap-3">
          <p className="system-sm-regular text-text-secondary">
            Review the <TextLink href="#security">security policy</TextLink> and{' '}
            <TextLink href="https://docs.dify.ai" target="_blank">
              API documentation
            </TextLink>
            .
          </p>
          <div className="flex items-center gap-4 system-sm-medium">
            <TextLink href="#members" underline="hover">
              Manage members
            </TextLink>
            <TextLink href="https://docs.dify.ai" target="_blank" underline="hover">
              External reference
            </TextLink>
          </div>
          <p dir="rtl" lang="ar" className="system-sm-regular text-text-secondary">
            اقرأ{' '}
            <TextLink href="https://docs.dify.ai" target="_blank">
              دليل التثبيت
            </TextLink>
            .
          </p>
        </div>
      ))
    })
  })
})
