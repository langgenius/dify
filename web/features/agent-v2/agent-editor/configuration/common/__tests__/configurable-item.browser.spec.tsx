import { render } from 'vitest-browser-react'
import { ConfigureSectionConfigurableItem } from '../configurable-item'

// Unit DOM tests have no layout or hit testing, so they cannot see the hidden badge covering the actions.
it('lets the pointer reach the remove action over the hidden badge while hovered', async () => {
  const onRemove = vi.fn()
  const screen = await render(
    <div style={{ width: 320 }}>
      <ConfigureSectionConfigurableItem
        badge="Agent"
        editAriaLabel="Edit item"
        icon={<span />}
        label="Item"
        removeAriaLabel="Remove item"
        onEdit={vi.fn()}
        onRemove={onRemove}
      />
    </div>,
  )
  const badge = screen.getByText('Agent').element()
  const remove = screen.getByRole('button', { name: 'Remove item' })

  await screen.getByText('Item').hover()
  await expect.element(remove).toBeVisible()

  const rect = badge.getBoundingClientRect()
  const hit = document.elementFromPoint(rect.right - 2, rect.top + rect.height / 2)
  expect(remove.element().contains(hit)).toBe(true)

  await remove.click()
  expect(onRemove).toHaveBeenCalledTimes(1)
})
