import type { ApiBasedExtensionResponse } from '@dify/contracts/api/console/api-based-extension/types.gen'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { Item } from '../item'

const { request } = vi.hoisted(() => ({ request: vi.fn() }))
vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request,
}))

describe('Item Component', () => {
  const mockData: ApiBasedExtensionResponse = {
    id: '1',
    name: 'Test Extension',
    api_endpoint: 'https://api.example.com',
    api_key: 'test-api-key',
  }
  const dialogHandle = createDialogHandle<ApiBasedExtensionResponse | undefined>()

  beforeEach(() => {
    vi.clearAllMocks()
    request.mockImplementation(() => Promise.resolve(Response.json({ result: 'success' })))
  })

  describe('Rendering', () => {
    it('should distinguish the edit and delete buttons for each extension by name', () => {
      render(
        <>
          <Item apiBasedExtension={mockData} canManage dialogHandle={dialogHandle} />
          <Item
            apiBasedExtension={{ ...mockData, id: '2', name: 'Another Extension' }}
            canManage
            dialogHandle={dialogHandle}
          />
        </>,
      )

      expect(
        screen.getByRole('button', { name: /common\.operation\.edit.*Test Extension/i }),
      ).toBeInTheDocument()
      expect(
        screen.getByRole('button', { name: /common\.operation\.delete.*Test Extension/i }),
      ).toBeInTheDocument()
      expect(
        screen.getByRole('button', { name: /common\.operation\.edit.*Another Extension/i }),
      ).toBeInTheDocument()
      expect(
        screen.getByRole('button', { name: /common\.operation\.delete.*Another Extension/i }),
      ).toBeInTheDocument()
    })
  })

  describe('Deletion', () => {
    it('should call delete mutation when confirming deletion', async () => {
      const user = userEvent.setup()
      render(<Item apiBasedExtension={mockData} canManage dialogHandle={dialogHandle} />)

      await user.click(screen.getByText('common.operation.delete'))
      const dialog = screen.getByRole('alertdialog', {
        name: /common\.operation\.delete.*Test Extension.*\?/i,
      })
      const confirmButton = within(dialog).getByRole('button', { name: 'common.operation.delete' })
      await user.click(confirmButton)

      await waitFor(() => {
        expect(request).toHaveBeenCalledTimes(1)
        const sent = request.mock.calls[0]![2].request as Request
        expect(sent.method).toBe('DELETE')
        expect(new URL(sent.url).pathname).toMatch(/\/api-based-extension\/1$/)
      })
      await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    })

    it('should close delete confirmation when clicking cancel button', async () => {
      const user = userEvent.setup()
      render(<Item apiBasedExtension={mockData} canManage dialogHandle={dialogHandle} />)
      await user.click(screen.getByText('common.operation.delete'))
      await user.click(screen.getByText('common.operation.cancel'))
      expect(request).not.toHaveBeenCalled()

      await waitFor(() => {
        expect(
          screen.queryByText(/common\.operation\.delete.*Test Extension.*\?/i),
        ).not.toBeInTheDocument()
      })
    })
  })
})
