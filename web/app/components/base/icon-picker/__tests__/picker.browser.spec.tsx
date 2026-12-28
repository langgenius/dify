import type { EmojiIcon } from '..'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { emojiCatalogOptions } from '../emoji-data'
import { IconPickerDialog } from './harness'
import { uploadImage } from './upload-image'

const emojis = [
  '😀',
  '😃',
  '😄',
  '😁',
  '😆',
  '😅',
  '😂',
  '🤣',
  '🥲',
  '☺️',
  '😊',
  '😇',
  '🙂',
  '😍',
  '😘',
  '😙',
  '😝',
  '🤪',
  '🤓',
  '😎',
]
const fake = setupFakeApi(() => ({
  console: {
    files: {
      upload: {
        post: ({ body }) => ({
          id: '00000000-0000-4000-8000-000000000001',
          name: 'uploaded-image',
          size: body.file.size,
        }),
      },
    },
  },
}))

beforeEach(() => localStorage.removeItem('dify-icon-picker-recent-emojis'))

const initial: EmojiIcon = { type: 'emoji', icon: '😀', background: '#FEF3F2' }

function Harness() {
  const [value, setValue] = useState(initial)
  return (
    <>
      <output aria-label="Saved icon">{value.icon}</output>
      <IconPickerDialog
        aria-label="Choose"
        value={value}
        onConfirm={(next) => {
          if (next.type === 'emoji') setValue(next)
        }}
      />
    </>
  )
}

it('navigates a visible candidate after filtering, confirms with Enter, and discards cancelled drafts', async () => {
  const client = new QueryClient()
  client.setQueryData(emojiCatalogOptions.queryKey, [
    {
      id: 'faces',
      label: 'Faces',
      items: emojis.map((emoji, index) => ({ emoji, label: `Face ${index}`, version: 1 })),
    },
  ])
  await render(
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>,
  )
  await page.getByRole('button', { name: 'Choose', exact: true }).click()
  await expect.element(page.getByRole('dialog', { name: 'app.iconPicker.title' })).toBeVisible()
  await expect.element(page.getByRole('tabpanel', { name: 'app.iconPicker.emoji' })).toBeVisible()
  await expect
    .element(page.getByRole('radiogroup', { name: 'app.iconPicker.chooseStyle' }))
    .toBeVisible()
  const input = page.getByRole('combobox', { name: 'app.iconPicker.search' })
  await expect.element(input).toHaveFocus()
  const clear = page.getByRole('button', { name: 'app.iconPicker.clearSearch' })
  await expect.element(clear).not.toBeInTheDocument()
  const unfilteredCount = page.getByRole('gridcell').all().length
  await input.fill('Face')
  await expect.poll(() => page.getByRole('gridcell').all().length).toBe(20)
  await userEvent.keyboard('{ArrowDown}{ArrowRight}')
  const first = page.getByRole('gridcell').first()
  await expect.element(input).not.toHaveAttribute('aria-activedescendant', first.element().id)
  await first.hover()
  await expect.element(input).toHaveAttribute('aria-activedescendant', first.element().id)
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(input).not.toHaveAttribute('aria-activedescendant', first.element().id)
  const chosen = document.getElementById(
    input.element().getAttribute('aria-activedescendant')!,
  )!.textContent
  await userEvent.keyboard('{Enter}')
  await expect.element(input).toHaveValue('Face')
  const green = page.getByRole('radio', { name: 'app.iconPicker.color.green' })
  await expect.element(green).toHaveTextContent(chosen)
  await green.click()
  await input.fill('Face 0')
  await expect.poll(() => page.getByRole('gridcell').all().length).toBe(1)
  await userEvent.keyboard('{Enter}')
  const finalEmoji = '😀'
  await expect.element(green).toBeChecked()
  await clear.click()
  await expect.element(input).toHaveValue('')
  await expect.element(input).toHaveFocus()
  await expect.element(clear).not.toBeInTheDocument()
  await expect.poll(() => page.getByRole('gridcell').all().length).toBe(unfilteredCount)
  await expect.element(green).toBeChecked()
  await page.getByRole('button', { name: 'app.iconPicker.ok' }).click()
  await expect
    .element(page.getByRole('status', { name: 'Saved icon' }))
    .toHaveTextContent(finalEmoji)
  const trigger = page.getByRole('button', { name: 'Choose', exact: true })
  await expect.element(trigger).toHaveFocus()
  await trigger.click()
  await expect.element(input).toHaveValue('')
  await page.getByRole('button', { name: 'app.iconPicker.tryYourLuck' }).click()
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
  await expect
    .element(page.getByRole('status', { name: 'Saved icon' }))
    .toHaveTextContent(finalEmoji)
  await trigger.click()
  await expect
    .element(page.getByRole('radio', { name: 'app.iconPicker.color.green' }))
    .toBeChecked()
  client.clear()
})

it('distinguishes keyboard focus from the selected color', async () => {
  const client = new QueryClient()
  client.setQueryData(emojiCatalogOptions.queryKey, [])
  await render(
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>,
  )
  await page.getByRole('button', { name: 'Choose', exact: true }).click()
  const red = page.getByRole('radio', { name: 'app.iconPicker.color.red' })
  const rose = page.getByRole('radio', { name: 'app.iconPicker.color.rose' })
  await expect.element(red).toBeChecked()
  expect(getComputedStyle(red.element()).outlineStyle).toBe('none')

  await userEvent.tab()
  await expect.element(red).toHaveFocus()
  expect(getComputedStyle(red.element()).outlineStyle).toBe('solid')
  expect(Number.parseFloat(getComputedStyle(red.element()).outlineWidth)).toBeGreaterThan(0)

  await userEvent.keyboard('{ArrowRight}')
  await expect.element(rose).toHaveFocus()
  await expect.element(rose).toBeChecked()
  expect(getComputedStyle(rose.element()).outlineStyle).toBe('solid')
  expect(getComputedStyle(red.element()).outlineStyle).toBe('none')

  await userEvent.tab()
  await expect
    .element(page.getByRole('button', { name: 'app.iconPicker.tryYourLuck' }))
    .toHaveFocus()
  await expect.element(rose).toBeChecked()
  expect(getComputedStyle(rose.element()).outlineStyle).toBe('none')
  client.clear()
})

it('locks image editing during submission and restores it after failure', async () => {
  const upload = hold(fake.console.files.upload.post)
  const client = new QueryClient()
  client.setQueryData(emojiCatalogOptions.queryKey, [])
  await render(
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>,
  )
  await page.getByRole('button', { name: 'Choose', exact: true }).click()
  await page.getByRole('tab', { name: 'app.iconPicker.image' }).click()
  const canvas = document.createElement('canvas')
  canvas.width = 100
  canvas.height = 100
  canvas.getContext('2d')!.fillRect(0, 0, 100, 100)
  const blob = await new Promise<Blob>((resolve) =>
    canvas.toBlob((value) => resolve(value!), 'image/png'),
  )
  await uploadImage(new File([blob], 'icon.png', { type: 'image/png' }))
  const crop = page.getByRole('group', { name: 'app.iconPicker.crop' })
  await expect.element(crop).toBeVisible()
  const cropElement = crop.element() as HTMLElement
  cropElement.focus()
  await expect.element(crop).toHaveFocus()
  const zoom = page.getByRole('slider', { name: 'app.iconPicker.zoom' })
  await page.getByRole('button', { name: 'app.iconPicker.ok' }).click()
  await expect.element(zoom).toBeDisabled()
  // Cropping and encoding take a while on a slow runner; wait for the request itself.
  await upload.arrived
  cropElement.focus()
  expect(document.activeElement).not.toBe(cropElement)
  upload.reject(apiError({ status: 503, code: 'UPLOAD_FAILED', message: 'Upload failed' }))
  await expect.element(page.getByRole('alert')).toBeVisible()
  await expect.element(zoom).toBeEnabled()

  // Hiding the tab resizes the cropper, which reports a crop after a delay. Run that delay here.
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  ;(page.getByRole('tab', { name: 'app.iconPicker.emoji' }).element() as HTMLElement).click()
  await new Promise((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve))),
  )
  vi.runAllTimers()
  vi.useRealTimers()
  await expect.element(crop).not.toBeInTheDocument()
  await expect.element(page.getByRole('alert')).not.toBeInTheDocument()
  await page.getByRole('tab', { name: 'app.iconPicker.image' }).click()
  await expect.element(page.getByRole('alert')).toBeVisible()

  cropElement.focus()
  await expect.element(crop).toHaveFocus()
  await userEvent.tab()
  await expect.element(zoom).toHaveFocus()
  await userEvent.keyboard('{ArrowRight}')
  await expect.element(page.getByRole('alert')).not.toBeInTheDocument()
  client.clear()
})

it('reaches every emoji of a large catalog from the keyboard', async () => {
  const client = new QueryClient()
  onTestFinished(() => client.clear())
  // The first group ends in a partial row, so moving down crosses into the next group.
  const sizes = { People: 200, Places: 400 }
  client.setQueryData(
    emojiCatalogOptions.queryKey,
    Object.entries(sizes).map(([label, size]) => ({
      id: label,
      label,
      items: Array.from({ length: size }, (_, index) => ({
        emoji: `${label[1]}${index}`,
        label: `${label} ${index}`,
        version: 1,
      })),
    })),
  )
  await render(
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>,
  )
  await page.getByRole('button', { name: 'Choose', exact: true }).click()
  const grid = page.getByRole('grid', { name: 'app.iconPicker.emoji' })
  const input = page.getByRole('combobox', { name: 'app.iconPicker.search' })
  await expect.element(grid).toHaveAttribute('aria-rowcount', '68')
  await expect.element(grid.getByRole('gridcell', { name: 'People 0', exact: true })).toBeVisible()
  expect(grid.getByRole('gridcell').all().length).toBeLessThan(200)

  await userEvent.keyboard('{ArrowDown>30/}')
  const target = grid
    .getByRole('rowgroup', { name: 'Places' })
    .getByRole('gridcell', { name: 'Places 54', exact: true })
  await expect.element(target).toBeInViewport({ ratio: 1 })
  await expect.element(input).toHaveAttribute('aria-activedescendant', target.element().id)
  await expect
    .element(
      grid
        .getByRole('row')
        .filter({ has: page.getByRole('gridcell', { name: 'Places 54', exact: true }) }),
    )
    .toHaveAttribute('aria-rowindex', '30')

  // Scrolling away keeps the highlight, so the next key continues from it.
  grid.element().scrollTo({ top: 0 })
  await expect
    .element(grid.getByRole('gridcell', { name: 'People 0', exact: true }))
    .toBeInViewport()
  await userEvent.keyboard('{ArrowDown}')
  const next = grid.getByRole('gridcell', { name: 'Places 63', exact: true })
  await expect.element(next).toBeInViewport({ ratio: 1 })
  await userEvent.keyboard('{Enter}')
  await page.getByRole('button', { name: 'app.iconPicker.ok' }).click()
  await expect.element(page.getByRole('status', { name: 'Saved icon' })).toHaveTextContent('l63')
})

async function openLargeCatalog() {
  const client = new QueryClient()
  onTestFinished(() => client.clear())
  client.setQueryData(emojiCatalogOptions.queryKey, [
    {
      id: 'faces',
      label: 'Faces',
      items: Array.from({ length: 600 }, (_, index) => ({
        emoji: `f${index}`,
        label: `Face ${index}`,
        version: 1,
      })),
    },
  ])
  await render(
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>,
  )
  await page.getByRole('button', { name: 'Choose', exact: true }).click()
  const grid = page.getByRole('grid', { name: 'app.iconPicker.emoji' })
  const cell = (index: number) => grid.getByRole('gridcell', { name: `Face ${index}`, exact: true })
  await expect.element(cell(0)).toBeVisible()
  return { grid, cell }
}

it('shows search results from the top after scrolling', async () => {
  const { grid, cell } = await openLargeCatalog()
  grid.element().scrollTo({ top: 1500 })
  await expect.element(cell(0)).not.toBeInTheDocument()

  await page.getByRole('combobox', { name: 'app.iconPicker.search' }).fill('Face')
  await expect.element(cell(0)).toBeInViewport({ ratio: 1 })
})

it('continues from the hovered emoji after a fast scroll', async () => {
  const { grid, cell } = await openLargeCatalog()
  grid.element().scrollTo({ top: 1000 })
  await expect.element(cell(297)).toBeInViewport({ ratio: 1 })
  await cell(297).hover()
  await expect.element(cell(297)).toHaveAttribute('data-highlighted')

  await userEvent.wheel(cell(297), { delta: { y: 600 } })
  await expect.element(cell(450)).toBeInViewport()
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(cell(306)).toBeInViewport({ ratio: 1 })
  await expect.element(cell(306)).toHaveAttribute('data-highlighted')
})

it('keeps the chosen emoji when Enter follows the pointer leaving the list', async () => {
  const { cell } = await openLargeCatalog()
  await cell(2).click()
  await cell(12).hover()
  await expect.element(cell(12)).toHaveAttribute('data-highlighted')
  await page.getByRole('button', { name: 'app.iconPicker.ok' }).hover()
  await expect.element(cell(12)).not.toHaveAttribute('data-highlighted')

  await userEvent.keyboard('{Enter}')
  await page.getByRole('button', { name: 'app.iconPicker.ok' }).click()
  await expect.element(page.getByRole('status', { name: 'Saved icon' })).toHaveTextContent('f2')
})

it('does not overlap rows when the browser font size is larger', async () => {
  document.documentElement.style.fontSize = '20px'
  onTestFinished(() => {
    document.documentElement.style.fontSize = ''
  })
  const { cell } = await openLargeCatalog()
  const bottom = cell(0).element().getBoundingClientRect().bottom
  expect(cell(9).element().getBoundingClientRect().top).toBeGreaterThanOrEqual(bottom)
})

it('returns to the same emojis after visiting another tab', async () => {
  const { grid, cell } = await openLargeCatalog()
  grid.element().scrollTo({ top: 1000 })
  await expect.element(cell(297)).toBeInViewport({ ratio: 1 })
  const top = cell(297).element().getBoundingClientRect().top

  // Rows are measured only once scrolling has settled, which the second visit is sure to follow.
  for (let visit = 0; visit < 2; visit++) {
    await page.getByRole('tab', { name: 'app.iconPicker.image' }).click()
    await expect.element(cell(297)).not.toBeInTheDocument()
    await page.getByRole('tab', { name: 'app.iconPicker.emoji' }).click()
    await expect.element(cell(297)).toBeInViewport()
  }
  expect(cell(297).element().getBoundingClientRect().top).toBe(top)
})

it('returns to the same emojis after leaving the tab in the middle of a scroll', async () => {
  const { grid, cell } = await openLargeCatalog()
  const nextFrames = () =>
    new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  const imageTab = page.getByRole('tab', { name: 'app.iconPicker.image' }).element() as HTMLElement
  // The end of a scroll is detected after a delay. Let that delay run out while the tab is hidden.
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  grid.element().scrollTo({ top: 1000 })
  await nextFrames()
  imageTab.click()
  await nextFrames()
  vi.advanceTimersByTime(1000)
  vi.useRealTimers()
  await expect.element(cell(297)).not.toBeInTheDocument()

  await page.getByRole('tab', { name: 'app.iconPicker.emoji' }).click()
  await expect.element(cell(297)).toBeInViewport()
})
