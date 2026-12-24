import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vite-plus/test'
import { ToolType } from '@/app/components/workflow/block-selector/types'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import Empty from '../empty'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

describe('Empty', () => {
  it.each([
    [ToolType.Custom, '/integrations/tools/api'],
    [ToolType.MCP, '/integrations/tools/mcp'],
  ])('links the %s empty state to its integration page', (type, href) => {
    render(<Empty type={type} />)

    expect(screen.getByRole('link')).toHaveAttribute('href', href)
  })

  it('links the workflow guide to Studio and the documentation', () => {
    render(<Empty type={ToolType.Workflow} />)

    expect(screen.getByRole('link', { name: /goToStudio/i })).toHaveAttribute('href', '/apps')
    expect(screen.getByRole('link', { name: /learnMore/i })).toHaveAttribute(
      'href',
      'https://docs.dify.ai/en/self-host/use-dify/workspace/tools#workflow',
    )
  })

  it('does not offer installation navigation in an agent empty state', () => {
    render(<Empty type={ToolType.Custom} isAgent />)

    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })
})
