import type { ComponentProps } from 'react'
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { DirectionProvider } from '@langgenius/dify-ui/direction-provider'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { Lightbox, LightboxContent, LightboxTrigger } from '..'

const svg = (width: number, height: number, fill = 'teal') =>
  `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="${width}" height="${height}" fill="${fill}" /></svg>`)}`

const items = [
  { value: 'a', src: svg(200, 100), name: 'first.svg', size: 1024 },
  { value: 'b', src: svg(300, 100), name: 'second.svg' },
  { value: 'c', src: svg(400, 100), name: 'third.svg' },
]

function Gallery(props: Omit<ComponentProps<typeof Lightbox>, 'items' | 'children'>) {
  return (
    <Lightbox items={items} {...props}>
      {items.map(({ value, name }) => (
        <LightboxTrigger key={value} value={value}>
          {`Open ${name}`}
        </LightboxTrigger>
      ))}
      <LightboxContent />
    </Lightbox>
  )
}

const viewer = (name: string) => page.getByRole('dialog', { name })
const button = (name: string) => page.getByRole('button', { name: `common.${name}` })

beforeEach(async () => {
  await page.viewport(960, 640)
})

it('opens the image of the pressed trigger and returns focus to it', async () => {
  await render(<Gallery />)
  const trigger = page.getByRole('button', { name: 'Open second.svg' })
  await trigger.click()
  await expect.element(viewer('second.svg')).toBeVisible()
  const image = viewer('second.svg').getByRole('img', { name: 'second.svg' })
  await expect.element(image).toBeVisible()
  expect((image.element() as HTMLImageElement).naturalWidth).toBe(300)
  await expect.element(page.getByText('300 × 100')).toBeVisible()
  await button('operation.close').click()
  await expect.element(viewer('second.svg')).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})

it('moves between images with the buttons, stops at the ends and keeps focus', async () => {
  const onValueChange = vi.fn()
  await render(<Gallery defaultOpen defaultValue="b" onValueChange={onValueChange} />)
  await expect.element(page.getByText('2 / 3')).toBeVisible()
  await button('lightbox.next').click()
  await expect.element(viewer('third.svg')).toBeVisible()
  await expect.element(button('lightbox.next')).toBeDisabled()
  await expect.element(button('lightbox.next')).toHaveFocus()
  await button('lightbox.previous').click()
  await button('lightbox.previous').click()
  await expect.element(viewer('first.svg')).toBeVisible()
  await expect.element(button('lightbox.previous')).toBeDisabled()
  expect(onValueChange.mock.calls.map(([value, { reason }]) => [value, reason])).toEqual([
    ['c', 'next-press'],
    ['b', 'previous-press'],
    ['a', 'previous-press'],
  ])
})

it('moves one image per arrow press, however long the key is held', async () => {
  await render(<Gallery defaultOpen />)
  await expect.element(viewer('first.svg')).toHaveFocus()
  await userEvent.keyboard('{ArrowRight>3/}')
  await expect.element(viewer('second.svg')).toBeVisible()
  await userEvent.keyboard('{ArrowLeft}')
  await expect.element(viewer('first.svg')).toBeVisible()
})

it('mirrors the arrow keys in a right-to-left interface', async () => {
  await render(
    <DirectionProvider direction="rtl">
      <Gallery defaultOpen />
    </DirectionProvider>,
  )
  await expect.element(viewer('first.svg')).toHaveFocus()
  await userEvent.keyboard('{ArrowLeft}')
  await expect.element(viewer('second.svg')).toBeVisible()
})

it('leaves out navigation for a single image and names an unnamed one', async () => {
  await render(
    <Lightbox items={[{ value: 'only', src: svg(200, 100) }]} defaultOpen>
      <LightboxContent />
    </Lightbox>,
  )
  await expect.element(viewer('workflow.common.preview')).toBeVisible()
  await expect.element(button('operation.zoomIn')).toBeVisible()
  await expect.element(button('lightbox.next')).not.toBeInTheDocument()
})

it('closes from the space around the image but not from the image', async () => {
  await render(<Gallery defaultOpen />)
  await viewer('first.svg').getByRole('img').click()
  await expect.element(button('operation.zoomOut')).toBeEnabled()
  await expect.element(viewer('first.svg')).toBeVisible()
  await viewer('first.svg').click({ position: { x: 480, y: 590 } })
  await expect.element(viewer('first.svg')).not.toBeInTheDocument()
})

it('closes alone when it was opened from another dialog', async () => {
  await render(
    <Dialog>
      <DialogTrigger>Open details</DialogTrigger>
      <DialogContent>
        <DialogTitle>Details</DialogTitle>
        <Gallery />
      </DialogContent>
    </Dialog>,
  )
  await page.getByRole('button', { name: 'Open details' }).click()
  await page.getByRole('button', { name: 'Open first.svg' }).click()
  await expect.element(viewer('first.svg')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(viewer('first.svg')).not.toBeInTheDocument()
  await expect.element(page.getByRole('dialog', { name: 'Details' })).toBeVisible()
})

it('keeps its clicks away from the card that holds the trigger', async () => {
  const onCardClick = vi.fn()
  await render(
    <div role="presentation" onClick={onCardClick}>
      <Gallery defaultOpen />
    </div>,
  )
  await button('lightbox.next').click()
  await expect.element(viewer('second.svg')).toBeVisible()
  await button('operation.close').click()
  await expect.element(viewer('second.svg')).not.toBeInTheDocument()
  expect(onCardClick).not.toHaveBeenCalled()
})

it('offers a retry when the image cannot be decoded', async () => {
  await render(
    <Lightbox
      items={[
        { value: 'broken', src: 'data:image/png;base64,aW52YWxpZA==', name: 'broken.png' },
        items[1]!,
      ]}
      defaultOpen
    >
      <LightboxContent />
    </Lightbox>,
  )
  await expect.element(page.getByRole('alert')).toBeVisible()
  await button('operation.retry').click()
  await expect.element(page.getByRole('alert')).toBeVisible()
  await button('lightbox.next').click()
  await expect.element(viewer('second.svg').getByRole('img')).toBeVisible()
  await expect.element(page.getByRole('alert')).not.toBeInTheDocument()
})
