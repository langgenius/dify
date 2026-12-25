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

  const overhangSlice = page.getByTestId('slice-overhang')
  await overhangSlice.hover()
  const overhangRemove = page.getByRole('button', { name: 'common.operation.remove' })
  await expect.element(overhangRemove).toBeVisible()

  const overhangSliceRect = overhangSlice.element().getBoundingClientRect()
  const overhangBtnRect = overhangRemove.element().getBoundingClientRect()
  // Overhang placement extends past the slice's inline-end edge into the card padding.
  expect(overhangBtnRect.right).toBeGreaterThan(overhangSliceRect.right + 4)

  // Pressing Escape while the action button has focus closes the action bar.
  overhangRemove.element().focus()
  await userEvent.keyboard('{Escape}')
  await expect.element(overhangRemove).not.toBeInTheDocument()
  expect(onDeleteOverhang).not.toHaveBeenCalled()
})
