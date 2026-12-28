import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { FormattedText } from '../../formatted'
import { EditSlice } from '../edit-slice'

const longChunkText =
  'Line one of child chunk content that wraps across multiple lines inside the clamped block container. '.repeat(
    6,
  )

it('renders the remove button unobstructed by line-clamp-4 and honors inside vs overhang placement', async () => {
  await page.viewport(640, 480)
  const onDeleteInside = vi.fn()
  const onDeleteOverhang = vi.fn()

  await render(
    <div style={{ width: 280, padding: 32 }}>
      <button type="button">Outside focus target</button>
      <FormattedText className="flex w-full flex-col gap-y-3">
        <EditSlice
          data-testid="slice-inside"
          label="C-1"
          text={longChunkText}
          actionPlacement="inside"
          onDelete={onDeleteInside}
        />
        <EditSlice
          data-testid="slice-overhang"
          label="C-2"
          text={longChunkText}
          actionPlacement="overhang"
          tabIndex={0}
          onDelete={onDeleteOverhang}
        />
      </FormattedText>
    </div>,
  )

  const insideSlice = page.getByTestId('slice-inside')
  await insideSlice.hover()
  const insideRemove = page.getByRole('button', { name: 'common.operation.remove' })
  await expect.element(insideRemove).toBeVisible()

  const insideSliceRect = insideSlice.element().getBoundingClientRect()
  const insideBtnRect = insideRemove.element().getBoundingClientRect()
  expect(insideBtnRect.width).toBeGreaterThan(0)
  expect(insideBtnRect.height).toBeGreaterThan(0)
  // Inside placement stays within the slice's inline-end edge.
  expect(insideBtnRect.right).toBeLessThanOrEqual(insideSliceRect.right + 1)

  await insideRemove.click()
  expect(onDeleteInside).toHaveBeenCalledOnce()
  await expect.element(insideRemove).not.toBeInTheDocument()

  // Overhang placement extends past the slice's inline-end edge, stays open when hovering the button, and clicks cleanly.
  const overhangSlice = page.getByTestId('slice-overhang')
  await overhangSlice.hover()
  const overhangRemove = page.getByRole('button', { name: 'common.operation.remove' })
  await expect.element(overhangRemove).toBeVisible()

  const overhangSliceRect = overhangSlice.element().getBoundingClientRect()
  const overhangBtnRect = overhangRemove.element().getBoundingClientRect()
  expect(overhangBtnRect.right).toBeGreaterThan(overhangSliceRect.right + 4)

  await overhangRemove.hover()
  await expect.element(overhangRemove).toBeVisible()
  await overhangRemove.click()
  expect(onDeleteOverhang).toHaveBeenCalledOnce()
  await expect.element(overhangRemove).not.toBeInTheDocument()

  // Focus/blur shows and hides the action bar without hover, and Escape dismisses it.
  const outsideButton = page.getByRole('button', { name: 'Outside focus target' })
  await outsideButton.hover()
  overhangSlice.element().focus()
  await expect.element(overhangSlice).toHaveFocus()
  await expect.element(overhangRemove).toBeVisible()
  outsideButton.element().focus()
  await expect.element(overhangRemove).not.toBeInTheDocument()

  overhangSlice.element().focus()
  await expect.element(overhangSlice).toHaveFocus()
  await expect.element(overhangRemove).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(overhangRemove).not.toBeInTheDocument()
})

it('places the remove action on the logical inline-end (left) edge in RTL layouts', async () => {
  await page.viewport(640, 480)
  await render(
    <div dir="rtl" style={{ width: 280, padding: 32 }}>
      <FormattedText className="flex w-full flex-col gap-y-3">
        <EditSlice
          data-testid="rtl-overhang"
          label="C-1"
          text={longChunkText}
          actionPlacement="overhang"
          onDelete={vi.fn()}
        />
      </FormattedText>
    </div>,
  )

  const rtlSlice = page.getByTestId('rtl-overhang')
  await rtlSlice.hover()
  const removeBtn = page.getByRole('button', { name: 'common.operation.remove' })
  await expect.element(removeBtn).toBeVisible()

  const sliceRect = rtlSlice.element().getBoundingClientRect()
  const btnRect = removeBtn.element().getBoundingClientRect()
  expect(btnRect.left).toBeLessThan(sliceRect.left - 4)
})
