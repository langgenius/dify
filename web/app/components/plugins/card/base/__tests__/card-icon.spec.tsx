import { fireEvent, render, screen } from '@testing-library/react'
import { renderToString } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import PluginIdentityIcon from '../../../marketplace/plugin-identity-icon'
import { getDarkIconUrl } from '../../../marketplace/plugin-identity-icon/asset-url'
import Icon from '../card-icon'

const theme = vi.hoisted(() => ({ current: 'light' }))
// boundary: control the resolved theme across server rendering and client hydration.
vi.mock('@/features/theme/hooks', () => ({ useResolvedTheme: () => theme.current }))

describe('Plugin card icon', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    theme.current = 'light'
  })

  it('lazy-loads URL icons and hides a failed image', () => {
    render(<Icon src="https://example.com/plugin-icon.png" />)

    const image = screen.getByAltText('')

    expect(image).toHaveAttribute('src', 'https://example.com/plugin-icon.png')
    expect(image).toHaveAttribute('loading', 'lazy')

    fireEvent.error(image)

    expect(image).not.toBeVisible()
  })

  it('fits a compact marketplace identity and distinguishes the saved MCP glyph from a broken icon', () => {
    const identity = { category: 'mcp' }
    const { container, rerender } = render(
      <Icon
        size="small"
        src={{ content: '🔗', background: '#6366f1' }}
        marketplaceIdentity={identity}
      />,
    )
    const glyph = container.querySelector('.i-custom-vender-other-mcp')
    expect(glyph).toBeVisible()
    expect(glyph?.parentElement).toHaveStyle({ background: '#6366f1' })
    rerender(<Icon size="small" src="/broken.svg" marketplaceIdentity={identity} />)
    const image = screen.getByAltText('')
    expect(image).toHaveAttribute('width', '32')
    fireEvent.error(image)
    expect(container.querySelector('[data-category="tool"]')).toBeVisible()
  })

  it('shows an available sole asset in either theme and falls back for null icons', () => {
    const { container, rerender } = render(
      <PluginIdentityIcon size={24} src={null} darkSrc="/single.svg" category="tool" />,
    )
    expect(container.querySelector('img')).toHaveAttribute('src', '/single.svg')
    theme.current = 'dark'
    rerender(<PluginIdentityIcon size={24} src={null} darkSrc="/single.svg" category="tool" />)
    expect(container.querySelector('img')).toHaveAttribute('src', '/single.svg')
    rerender(<PluginIdentityIcon size={24} src={null} darkSrc={null} category="tool" />)
    expect(container.querySelector('[data-category="tool"]')).toBeVisible()
  })

  it('renders the category artwork when the server image already failed before hydration', () => {
    const icon = <Icon src="/broken.svg" marketplaceIdentity={{ category: 'endpoint' }} />
    const container = document.createElement('div')
    document.body.append(container)
    container.innerHTML = renderToString(icon)
    const image = container.querySelector('img')!
    Object.defineProperties(image, { complete: { value: true }, naturalWidth: { value: 0 } })

    render(icon, { container, hydrate: true })

    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('[data-category="extension"]')).toBeVisible()
  })

  it('hydrates a saved dark preference and retries a failed brand image after switching sources', () => {
    vi.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(false)
    theme.current = 'dark'
    const darkSrc = getDarkIconUrl('/plugins/org/brand/icon', './_assets/brand_assets/dark.svg')
    const icon = () => (
      <Icon src="/brand.svg" marketplaceIdentity={{ category: 'model', darkSrc }} />
    )
    const container = document.createElement('div')
    document.body.append(container)
    container.innerHTML = renderToString(icon())
    expect(container.querySelector('img')).toHaveAttribute('src', '/brand.svg')

    const { rerender } = render(icon(), { container, hydrate: true })
    expect(container.querySelector('img')).toHaveAttribute(
      'src',
      '/plugins/org/brand/_assets/brand_assets/dark.svg',
    )
    const tile = container.querySelector('img')!.parentElement
    fireEvent.error(container.querySelector('img')!)
    expect(container.querySelector('img')).toHaveAttribute('src', '/brand.svg')
    expect(container.querySelector('img')?.parentElement).toBe(tile)
    fireEvent.error(container.querySelector('img')!)
    const fallback = container.querySelector('[data-category="model"]')
    expect(fallback).toBeVisible()
    expect(fallback?.parentElement).toBe(tile)

    theme.current = 'light'
    rerender(icon())
    expect(container.querySelector('img')).toHaveAttribute('src', '/brand.svg')
    theme.current = 'dark'
    rerender(icon())
    expect(container.querySelector('img')).toHaveAttribute('src', darkSrc)
  })
})
