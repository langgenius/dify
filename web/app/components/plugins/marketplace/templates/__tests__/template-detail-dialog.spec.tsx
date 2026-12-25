import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { screen } from '@testing-library/react'
import { ThemeProvider } from '@/features/theme/provider'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { TemplateDetailDialogContent } from '../template-detail-dialog'

const template: MarketplaceTemplate = {
  id: 'template-a',
  template_name: 'Template A',
  overview: '',
  icon: '',
  icon_background: '',
  icon_file_key: '',
  publisher_unique_handle: 'dify',
  usage_count: 0,
  categories: [],
}

it('loads another template in its own document', () => {
  const dialog = (shown: MarketplaceTemplate) => (
    <ThemeProvider defaultPreference="dark">
      <Dialog open>
        <TemplateDetailDialogContent template={shown} onInstall={vi.fn()} />
      </Dialog>
    </ThemeProvider>
  )
  const { rerender } = renderWithConsoleQuery(dialog(template))
  const firstFrame = screen.getByTitle(/^Template A/)

  rerender(dialog({ ...template, id: 'template-b', template_name: 'Template B' }))

  // Changing the address of a kept iframe would add to the page's own history.
  expect(firstFrame).not.toBeInTheDocument()
  expect(screen.getByTitle(/^Template B/)).toHaveAttribute('inert')
})
