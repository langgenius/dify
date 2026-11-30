import type { ComponentProps } from 'react'
import { createRef } from 'react'
import { page } from 'vite-plus/test/browser'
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
