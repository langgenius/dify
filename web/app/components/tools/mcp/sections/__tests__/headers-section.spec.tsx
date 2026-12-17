import { render, screen } from '@testing-library/react'
import HeadersSection from '../headers-section'

const renderHeaders = (isCreate: boolean, keys: string[]) =>
  render(
    <HeadersSection
      isCreate={isCreate}
      onHeadersChange={vi.fn()}
      headers={keys.map((key, index) => ({ id: String(index), key, value: 'value' }))}
    />,
  )

it.each([{ keys: ['Authorization'] }, { keys: ['', 'Authorization'] }])(
  'shows saved-header guidance for existing nonblank keys: $keys',
  ({ keys }) => {
    renderHeaders(false, keys)
    expect(screen.getByText('tools.mcp.modal.maskedHeadersTip')).toBeInTheDocument()
  },
)

it.each([
  { isCreate: true, keys: ['Authorization'] },
  { isCreate: false, keys: ['', '   '] },
])('hides saved-header guidance when create=$isCreate and keys=$keys', ({ isCreate, keys }) => {
  renderHeaders(isCreate, keys)
  expect(screen.queryByText('tools.mcp.modal.maskedHeadersTip')).not.toBeInTheDocument()
})
