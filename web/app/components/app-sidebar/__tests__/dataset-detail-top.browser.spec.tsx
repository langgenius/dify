import { render } from '@/test/render-with-router'
import { DatasetDetailTop } from '../dataset-detail-top'

it('returns to the knowledge list', async () => {
  const screen = await render(<DatasetDetailTop expand onToggle={vi.fn()} />)
  await expect
    .element(screen.getByRole('link', { name: 'navigation.menus.datasets' }))
    .toHaveAttribute('href', '/datasets')
})
