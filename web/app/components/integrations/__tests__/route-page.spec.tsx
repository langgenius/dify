import { render as renderWithoutRouter, screen } from '@testing-library/react'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { IntegrationsRoutePage } from '../route-page'

const navigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

vi.mock('../index', () => ({
  default: ({ section }: { section: string }) => <p>{`section: ${section}`}</p>,
}))

describe('IntegrationsRoutePage', () => {
  it('renders the section of the current integrations path', () => {
    navigation.navigate('/integrations/tools/mcp')
    render(<IntegrationsRoutePage />)

    expect(screen.getByText('section: mcp')).toBeInTheDocument()
  })

  it('renders nothing for a path the route segment redirects', () => {
    navigation.navigate('/integrations/tools')
    const { container } = render(<IntegrationsRoutePage />)

    expect(container).toBeEmptyDOMElement()
  })
})
