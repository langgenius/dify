import type { ReactNode } from 'react'
import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { renderRoutePage } from '@/test/route-page'
import { Component as TemplatesPage } from '../templates.route'

const visit = (url: string) => renderRoutePage(TemplatesPage, { path: '/templates/*', url })

vi.mock('@/app/components/plugins/marketplace/templates/template-detail-route', () => ({
  TemplateDetailRouteProvider: ({
    children,
    initialSelection,
  }: {
    children: ReactNode
    initialSelection?: { id: string }
  }) => (
    <div data-testid="template-route" data-template-id={initialSelection?.id ?? ''}>
      {children}
    </div>
  ),
}))

vi.mock('@/app/components/plugins/marketplace/templates', () => ({
  EmbeddedTemplatesMarketplace: ({
    category,
    page,
    query,
    sortBy,
    sortOrder,
    view,
  }: {
    category: string
    page: number
    query: string
    sortBy?: string
    sortOrder?: string
    view?: string
  }) => (
    <div
      data-testid="catalog"
      data-page={page}
      data-sort-by={sortBy}
      data-sort-order={sortOrder}
      data-view={view}
    >
      {`Templates catalog: ${category}:${query}`}
    </div>
  ),
}))

describe('embedded templates route', () => {
  it('renders the templates catalog at /templates', () => {
    visit('/templates?q=agent')

    expect(screen.getByText('Templates catalog: all:agent')).toBeInTheDocument()
  })

  it('passes a supported path category to the templates catalog', () => {
    visit('/templates/marketing')

    expect(screen.getByText('Templates catalog: marketing:')).toBeInTheDocument()
  })

  it('validates page, view and sort params at the route boundary', () => {
    visit('/templates?page=3&q=agent&sort_by=created_at&sort_order=ASC&view=search')

    const catalog = screen.getByTestId('catalog')
    expect(catalog).toHaveAttribute('data-page', '3')
    expect(catalog).toHaveAttribute('data-sort-by', 'created_at')
    expect(catalog).toHaveAttribute('data-sort-order', 'ASC')
    expect(catalog).toHaveAttribute('data-view', 'search')
  })

  it('falls back to defaults for unsupported page, view and sort params', () => {
    visit('/templates?page=-2&q=agent&sort_by=garbage&sort_order=sideways&view=iframe')

    const catalog = screen.getByTestId('catalog')
    expect(catalog).toHaveAttribute('data-page', '1')
    expect(catalog).not.toHaveAttribute('data-sort-by')
    expect(catalog).not.toHaveAttribute('data-sort-order')
    expect(catalog).not.toHaveAttribute('data-view')
  })

  it('opens /templates/{publisher}/{uuid} as the all catalog with a selected template', () => {
    const templateId = 'c558a1fb-bb8c-4a5e-9404-d681c6659cf2'
    visit(`/templates/langgenius/${templateId}`)

    expect(screen.getByText('Templates catalog: all:')).toBeInTheDocument()
    expect(screen.getByTestId('template-route')).toHaveAttribute('data-template-id', templateId)
  })

  it('opens template recommendations in the existing Dify import flow', async () => {
    const route = visit('/templates?tid=template%2Fone')

    await waitFor(() => expect(route.url()).toBe('/apps?template-id=template%2Fone'))
  })
})
