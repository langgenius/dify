import type { ApiPartView } from '../../data/api-reference'
import axe from 'axe-core'
import { describe, expect, it } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { isExternalHref } from '../../site/links'
import { ApiPart } from '../api-reference'
import { HeadingAnchor } from '../heading'
import { DocsShell } from '../layout'
import { TextLink } from '../link'
import { Toc } from '../toc'
import { renderWithRouter } from './router'

describe('isExternalHref', () => {
  it('matches http, https and protocol-relative URLs only', () => {
    expect(isExternalHref('https://base-ui.com')).toBe(true)
    expect(isExternalHref('http://example.com')).toBe(true)
    expect(isExternalHref('//example.com/docs')).toBe(true)
    expect(isExternalHref('/components/button')).toBe(false)
    expect(isExternalHref('#examples')).toBe(false)
    expect(isExternalHref('mailto:hello@example.com')).toBe(false)
    expect(isExternalHref('tel:+1234567890')).toBe(false)
  })
})

describe('TextLink', () => {
  it('underlines links by default and shows an outline focus ring on keyboard focus', async () => {
    await renderWithRouter(
      <p>
        Read the <TextLink href="/components/button">Button</TextLink> guide.
      </p>,
    )

    const link = page.getByRole('link', { name: 'Button' })
    const element = link.element()
    expect(getComputedStyle(element).textDecorationLine).toContain('underline')

    await userEvent.tab()
    await expect.element(link).toHaveFocus()
    const focusedStyle = getComputedStyle(element)
    expect(focusedStyle.outlineStyle).toBe('solid')
    expect(focusedStyle.outlineOffset).toBe('2px')
  })

  it('adds an external icon for web URLs only and hardens target="_blank" links', async () => {
    await renderWithRouter(
      <main>
        <TextLink href="https://base-ui.com/react" target="_blank" rel="external">
          Base UI
        </TextLink>
        <TextLink href="mailto:hello@example.com">Email support</TextLink>
      </main>,
    )

    const external = page.getByRole('link', { name: 'Base UI (opens in a new tab)' })
    const externalEl = external.element()
    expect(externalEl).toHaveAttribute('rel', 'external noopener noreferrer')
    expect(externalEl.querySelector('.i-ri-arrow-right-up-line')).not.toBeNull()

    const mailto = page.getByRole('link', { name: 'Email support' }).element()
    expect(mailto.querySelector('.i-ri-arrow-right-up-line')).toBeNull()

    const results = await axe.run(page.getByRole('main').element())
    expect(results.violations.map((violation) => violation.id)).toEqual([])
  })
})

describe('HeadingAnchor and Toc', () => {
  it('links the heading text without exposing a decorative anchor glyph', async () => {
    await render(
      <HeadingAnchor as="h2" id="overview">
        Overview
      </HeadingAnchor>,
    )

    const link = page.getByRole('link', { name: 'Overview', exact: true })
    await expect.element(link).toHaveAttribute('href', '#overview')
    expect(link.element().textContent).toBe('Overview')
    expect(link.element().querySelector('.i-ri-link')).toHaveAttribute('aria-hidden', 'true')
  })

  it('makes anchor headings programmatically focusable and marks active TOC items with aria-current="location"', async () => {
    await render(
      <div>
        <Toc
          entries={[
            { id: 'overview', title: 'Overview', depth: 2 },
            { id: 'examples', title: 'Examples', depth: 2 },
          ]}
        />
        <main>
          <HeadingAnchor as="h2" id="overview">
            Overview
          </HeadingAnchor>
          <div style={{ height: 2000 }} />
          <HeadingAnchor as="h2" id="examples">
            Examples
          </HeadingAnchor>
          <div style={{ height: 2000 }} />
        </main>
      </div>,
    )

    const heading = page.getByRole('heading', { level: 2, name: 'Overview' })
    await expect.element(heading).toHaveAttribute('tabindex', '-1')

    const tocLink = page
      .getByRole('navigation', { name: 'On this page' })
      .getByRole('link', { name: 'Overview' })
    await expect.element(tocLink).toHaveAttribute('aria-current', 'location')

    await userEvent.tab()
    await expect.element(tocLink).toHaveFocus()
    expect(getComputedStyle(tocLink.element()).outlineOffset).toBe('-2px')
  })
})

describe('ApiPart inherited links', () => {
  it('uses consistent, disambiguated link names for the same upstream URL', async () => {
    const inheritedProp = {
      name: 'render',
      type: 'ReactElement',
      typeTokens: [{ text: 'ReactElement', color: 'type' as const }],
      default: null,
      defaultTokens: null,
      description: [],
      required: false,
      deprecated: false,
    }
    const passthroughPart: ApiPartView = {
      name: 'CustomTrigger',
      description: [],
      props: [],
      combinations: [],
      inherited: {
        part: null,
        url: 'https://base-ui.com/react/components/dialog#trigger',
        props: [inheritedProp],
      },
      dataAttributes: [],
      cssVariables: [],
    }
    const hybridPart: ApiPartView = {
      ...passthroughPart,
      name: 'CustomButton',
      props: [{ ...inheritedProp, name: 'variant', type: "'primary'" }],
    }

    await renderWithRouter(
      <div>
        <ApiPart part={passthroughPart} />
        <ApiPart part={hybridPart} />
      </div>,
    )

    const passthroughLinks = page
      .getByRole('link', { name: 'Base UI CustomTrigger docs' })
      .elements()
    expect(passthroughLinks).toHaveLength(1)
    expect(passthroughLinks[0]).toHaveAttribute('href', passthroughPart.inherited?.url)

    const hybridLinks = page.getByRole('link', { name: 'Base UI CustomButton docs' }).elements()
    expect(hybridLinks).toHaveLength(2)
    expect(
      hybridLinks.every((link) => link.getAttribute('href') === hybridPart.inherited?.url),
    ).toBe(true)
  })
})

describe('Mobile navigation GitHub link', () => {
  it('exposes the GitHub repository link inside the mobile drawer on narrow viewports', async () => {
    await page.viewport(390, 844)
    await renderWithRouter(
      <DocsShell>
        <main id="main">
          <h1 tabIndex={-1}>Dialog</h1>
        </main>
      </DocsShell>,
    )

    await userEvent.click(page.getByRole('button', { name: 'Open navigation' }))
    const githubLink = page.getByRole('dialog').getByRole('link', { name: 'GitHub repository' })
    await expect.element(githubLink).toBeVisible()
  })
})
