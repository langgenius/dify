import type { ComponentProps } from 'react'
import { createRef } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { FieldHelpLink, TextLink } from '..'

it('marks a new-tab link for assistive technology and keeps its arrow on the last line of text', async () => {
  await page.viewport(400, 400)
  const screen = await render(
    <p style={{ width: '1px' }}>
      Read the{' '}
      <TextLink href="https://docs.dify.ai" target="_blank">
        deployment guide
      </TextLink>
    </p>,
  )
  const link = screen.getByRole('link', { name: 'deployment guide common.operation.opensInNewTab' })
  await expect.element(link).toHaveAttribute('rel', 'noopener noreferrer')
  await expect.element(link).toHaveAttribute('data-external')

  const anchor = link.element() as HTMLAnchorElement
  const arrow = anchor.querySelector('[aria-hidden="true"] > span')!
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

it('keeps a caller rel and leaves same-tab links without the new-tab affordance', async () => {
  const screen = await render(
    <>
      <TextLink href="https://example.com" target="_blank" rel="noreferrer">
        Partner
      </TextLink>
      <TextLink href="/apps">Apps</TextLink>
    </>,
  )
  await expect
    .element(screen.getByRole('link', { name: 'Partner common.operation.opensInNewTab' }))
    .toHaveAttribute('rel', 'noreferrer')
  const sameTab = screen.getByRole('link', { name: 'Apps', exact: true })
  await expect.element(sameTab).not.toHaveAttribute('rel')
  await expect.element(sameTab).not.toHaveAttribute('data-external')
})

it('renders a router link with the shared styling and forwards its ref', async () => {
  const RouterLink = ({ children, ...props }: ComponentProps<'a'>) => (
    <a data-router="" {...props}>
      {children}
    </a>
  )
  const ref = createRef<HTMLAnchorElement>()
  const screen = await render(
    <TextLink ref={ref} className="system-xs-medium" render={<RouterLink href="/apps" />}>
      Apps
    </TextLink>,
  )
  const link = screen.getByRole('link', { name: 'Apps', exact: true })
  await expect.element(link).toHaveAttribute('href', '/apps')
  await expect.element(link).toHaveAttribute('data-router')
  await expect.element(link).toHaveClass('text-text-accent', 'system-xs-medium')
  expect(ref.current).toBe(link.element())
})

it('gives a field help link the same new-tab affordance', async () => {
  const screen = await render(
    <FieldHelpLink href="https://docs.dify.ai" target="_blank">
      How to get
    </FieldHelpLink>,
  )
  const link = screen.getByRole('link', { name: 'How to get common.operation.opensInNewTab' })
  await expect.element(link).toHaveAttribute('rel', 'noopener noreferrer')
  await expect.element(link).toHaveAttribute('data-external')
})

it('keeps the new-tab arrow unshrunk and aligned inside a truncated flex link', async () => {
  await page.viewport(400, 400)
  const screen = await render(
    <div style={{ width: '130px' }}>
      <TextLink
        href="https://docs.dify.ai"
        target="_blank"
        className="flex items-center overflow-hidden system-xs-medium"
      >
        <span className="min-w-0 truncate">How to configure Firecrawl API key</span>
      </TextLink>
    </div>,
  )
  const anchor = screen
    .getByRole('link', { name: /^How to configure Firecrawl API key\b/ })
    .element() as HTMLAnchorElement
  const label = anchor.querySelector('span.truncate')!
  const arrow = anchor.querySelector('[aria-hidden="true"] > span')!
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

it('mirrors the new-tab arrow and places it at the inline end in RTL', async () => {
  await page.viewport(400, 400)
  const screen = await render(
    <div dir="rtl" className="p-4 system-sm-medium">
      <TextLink href="https://docs.dify.ai" target="_blank">
        اقرأ الدليل
      </TextLink>
    </div>,
  )
  const anchor = screen
    .getByRole('link', { name: 'اقرأ الدليل common.operation.opensInNewTab' })
    .element() as HTMLAnchorElement
  const arrow = anchor.querySelector('[aria-hidden="true"] > span')!
  const range = document.createRange()
  const text = anchor.firstChild as Text
  range.setStart(text, 0)
  range.setEnd(text, text.length)
  const textBox = range.getBoundingClientRect()
  const arrowBox = arrow.getBoundingClientRect()

  expect(arrowBox.right).toBeLessThanOrEqual(textBox.left + 1)
  expect(getComputedStyle(arrow).scale).toBe('-1 1')
})

it('shows underline on hover and a focus ring on keyboard focus', async () => {
  await page.viewport(400, 400)
  const screen = await render(
    <div className="p-4">
      <TextLink href="https://docs.dify.ai" target="_blank">
        Documentation
      </TextLink>
    </div>,
  )
  const link = screen.getByRole('link', { name: /^Documentation\b/ })
  const anchor = link.element() as HTMLAnchorElement

  expect(getComputedStyle(anchor).textDecorationLine).toBe('none')
  await link.hover()
  await expect.poll(() => getComputedStyle(anchor).textDecorationLine).toBe('underline')

  await userEvent.tab()
  await expect.element(link).toHaveFocus()
  expect(getComputedStyle(anchor).boxShadow).not.toBe('none')
})
