import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import PageSelector from '../index'

it('expands, collapses and previews a Notion page by keyboard without selecting it', async () => {
  const parent = {
    page_id: 'parent',
    page_name: 'Workspace',
    parent_id: 'root',
    page_icon: null,
    type: 'page',
    is_bound: false,
    workspace_id: 'workspace',
  }
  const child = { ...parent, page_id: 'child', page_name: 'Notes', parent_id: 'parent' }
  const onPreview = vi.fn()
  const onSelect = vi.fn()
  const screen = await render(
    <PageSelector
      value={new Set()}
      disabledValue={new Set()}
      searchValue=""
      list={[parent, child]}
      pagesMap={{ parent, child }}
      onPreview={onPreview}
      onSelect={onSelect}
    />,
  )

  const checkbox = screen.getByRole('checkbox', { name: 'Workspace' })
  await expect.element(checkbox).toBeVisible()
  await userEvent.tab()
  await expect.element(checkbox).toHaveFocus()
  await userEvent.tab()
  const toggle = screen.getByRole('button', { name: 'Workspace' })
  await expect.element(toggle).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(toggle).toHaveAttribute('aria-expanded', 'true')
  await expect.element(screen.getByRole('checkbox', { name: 'Notes' })).toBeVisible()
  await userEvent.keyboard(' ')
  await expect.element(toggle).toHaveAttribute('aria-expanded', 'false')
  await expect.element(screen.getByRole('checkbox', { name: 'Notes' })).not.toBeInTheDocument()

  await userEvent.tab()
  const preview = screen.getByRole('button', { name: 'common.dataSource.notion.selector.preview' })
  await expect.element(preview).toHaveFocus()
  await expect.element(preview).toBeVisible()
  await userEvent.keyboard('{Enter}')
  expect(onPreview).toHaveBeenCalledExactlyOnceWith('parent')
  expect(onSelect).not.toHaveBeenCalled()
})
