import { act, fireEvent, render, screen } from '@testing-library/react'
import { useSyncExternalStore } from 'react'
import { renderToString } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { createStore } from 'zustand'
import PluginIdentityIcon, {
  PluginIdentityArtwork,
} from '../../../marketplace/plugin-identity-icon'
import { getDarkIconUrl } from '../../../marketplace/plugin-identity-icon/asset-url'
import Icon from '../card-icon'

const themeStore = createStore(() => ({ current: 'light' }))
const readTheme = () => themeStore.getState().current
// boundary: control the resolved theme across server rendering and client hydration.
vi.mock('@/features/theme/hooks', () => ({
  useResolvedTheme: () => useSyncExternalStore(themeStore.subscribe, readTheme, readTheme),
}))

describe('Plugin card icon', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    themeStore.setState({ current: 'light' })
  })

  it('lazy-loads URL icons and hides a failed image', () => {
    vi.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(false)
    render(<Icon src="https://example.com/plugin-icon.png" />)

    const image = screen.getByAltText('')

    expect(image).toHaveAttribute('src', 'https://example.com/plugin-icon.png')
    expect(image).toHaveAttribute('loading', 'lazy')

    fireEvent.error(image)

    expect(image).not.toBeInTheDocument()
  })

  it('preserves a user-selected link emoji on non-MCP tools', () => {
    render(<Icon src={{ content: '🔗', background: '#123456' }} category="tool" />)
    expect(screen.getByText('🔗')).toHaveStyle({ background: '#123456' })
  })

  it('preserves partially configured emoji without changing the accessible name of its button', () => {
    const button = (src: { content?: string; background?: string }) => (
      <button type="button">
        <PluginIdentityArtwork size={20} category="mcp" src={src} />
        Run report
      </button>
    )
    const { rerender } = render(button({ background: '#abcdef' }))
    expect(screen.getByText('🤖')).toHaveStyle({ background: '#abcdef' })
    rerender(button({ content: '🚀' }))
    expect(screen.getByText('🚀')).toHaveStyle({ background: '#FFEAD5' })
    expect(screen.getByRole('button', { name: 'Run report' })).toBeVisible()
  })

  it('shows an available sole asset in either theme and falls back for null icons', () => {
    const { container, rerender } = render(
      <PluginIdentityIcon size={24} src={null} darkSrc="/single.svg" category="tool" />,
    )
    expect(container.querySelector('img')).toHaveAttribute('src', '/single.svg')
    themeStore.setState({ current: 'dark' })
    rerender(<PluginIdentityIcon size={24} src={null} darkSrc="/single.svg" category="tool" />)
    expect(container.querySelector('img')).toHaveAttribute('src', '/single.svg')
    rerender(<PluginIdentityIcon size={24} src={null} darkSrc={null} category="tool" />)
    expect(container.querySelector('[data-category="tool"]')).toBeVisible()
  })

  it('renders the category artwork when the server image already failed before hydration', () => {
    const icon = <Icon src="/broken.svg" category="endpoint" />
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
    themeStore.setState({ current: 'dark' })
    const darkSrc = getDarkIconUrl('/plugins/org/brand/icon', './_assets/brand_assets/dark.svg')
    const icon = () => <Icon src="/brand.svg" category="model" darkSrc={darkSrc} />
    const container = document.createElement('div')
    document.body.append(container)
    container.innerHTML = renderToString(icon())
    expect(container.querySelector('img')).toHaveAttribute('src', '/brand.svg')

    render(icon(), { container, hydrate: true })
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

    act(() => themeStore.setState({ current: 'light' }))
    expect(container.querySelector('img')).toHaveAttribute('src', '/brand.svg')
    act(() => themeStore.setState({ current: 'dark' }))
    expect(container.querySelector('img')).toHaveAttribute('src', darkSrc)
  })
})
