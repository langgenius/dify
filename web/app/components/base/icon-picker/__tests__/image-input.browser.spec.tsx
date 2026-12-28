import { useState } from 'react'
import { cdp, page, server, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { dropFixtureFile } from '@/test/browser-file-drag'
import { setupFakeApi } from '@/test/fake-api'
import { createGifFile, createImageFile, readImagePixels } from '@/test/fixtures/image-files'
import { createIconPickerEnvironment } from '@/test/icon-picker'
import { ImageIconInput } from '../image-input'
import { IconPickerCaller } from './icon-picker-caller'
import { uploadImage } from './upload-image'

// The contract requires UUID file ids; derive a stable one from each readable key.
const fileId = (key: string) =>
  `00000000-0000-4000-8000-${Array.from(key, (char) => char.charCodeAt(0).toString(16))
    .join('')
    .slice(0, 12)
    .padStart(12, '0')}`
const fake = setupFakeApi(() => ({
  console: {
    files: {
      upload: {
        post: ({ body }) => ({
          id: fileId('saved-image'),
          name: 'uploaded-image',
          size: body.file.size,
        }),
      },
    },
  },
}))
afterEach(() => {
  vi.restoreAllMocks()
})

async function openPicker() {
  const { Wrapper } = createIconPickerEnvironment()
  await render(
    <Wrapper>
      <IconPickerCaller />
    </Wrapper>,
  )
  await page.getByRole('button', { name: 'Choose icon' }).click()
  await page.getByRole('tab', { name: 'app.iconPicker.image' }).click()
}

it('crops a decoded static image into the square bytes saved by the picker', async () => {
  await page.viewport(640, 600)
  await openPicker()
  await uploadImage(await createImageFile())
  await expect.element(page.getByRole('group', { name: 'app.iconPicker.crop' })).toBeVisible()
  await expect.element(page.getByRole('slider', { name: 'app.iconPicker.zoom' })).toBeVisible()
  const save = page.getByRole('button', { name: 'app.iconPicker.ok' })
  await expect.element(save).toBeEnabled()
  await save.click()
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  await expect
    .element(page.getByRole('status', { name: 'Saved icon' }))
    .toMatchTextContent(fileId('saved-image'))
  const file = fake.console.files.upload.post.mock.calls[0]![0].body.file
  expect(file).toMatchObject({ name: 'photo.png' })
  expect(await readImagePixels(file)).toEqual({
    width: 80,
    height: 80,
    left: [255, 0, 0, 255],
    right: [0, 0, 255, 255],
  })
})

it('preserves a GIF as the original decodable file without cropping', async () => {
  await page.viewport(640, 600)
  await openPicker()
  const file = createGifFile()
  await uploadImage(file)
  const preview = page.getByRole('img', { name: 'app.iconPicker.image' })
  await expect.element(preview).toBeVisible()
  await expect.poll(() => (preview.element() as HTMLImageElement).naturalWidth).toBe(1)
  await expect
    .element(page.getByRole('group', { name: 'app.iconPicker.crop' }))
    .not.toBeInTheDocument()
  await page.getByRole('button', { name: 'app.iconPicker.ok' }).click()
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  expect(
    new Uint8Array(await fake.console.files.upload.post.mock.calls[0]![0].body.file.arrayBuffer()),
  ).toEqual(new Uint8Array(await file.arrayBuffer()))
  await expect.element(page.getByRole('img', { name: 'Saved icon preview' })).toBeVisible()
})

it('releases the selected resource on Cancel and opens a fresh image session', async () => {
  await page.viewport(640, 600)
  // boundary: object URL release is a browser-owned image resource effect.
  const revoke = vi.spyOn(URL, 'revokeObjectURL')
  await openPicker()
  await uploadImage(createGifFile())
  const preview = page.getByRole('img', { name: 'app.iconPicker.image' })
  await expect.element(preview).toBeVisible()
  await expect.poll(() => (preview.element() as HTMLImageElement).naturalWidth).toBe(1)
  const url = (preview.element() as HTMLImageElement).src
  await page.getByRole('button', { name: 'app.iconPicker.cancel' }).click()
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  expect(revoke).toHaveBeenCalledWith(url)
  await expect.element(page.getByRole('button', { name: 'Choose icon' })).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await page.getByRole('tab', { name: 'app.iconPicker.image' }).click()
  await expect.element(page.getByRole('button', { name: 'common.imageInput.browse' })).toBeVisible()
  await expect
    .element(page.getByRole('button', { name: 'common.imageInput.browse' }))
    .toHaveAccessibleDescription('common.imageInput.supportedFormats')
  await expect.element(page.getByRole('button', { name: 'app.iconPicker.ok' })).toBeDisabled()
})

it('invalidates an unreadable image and lets a replacement be saved', async () => {
  await page.viewport(640, 600)
  await openPicker()
  await uploadImage(new File(['broken'], 'photo.png', { type: 'image/png' }))
  await expect
    .element(page.getByRole('alert'))
    .toHaveTextContent('common.imageUploader.uploadFromComputerReadError')
  await expect.element(page.getByRole('button', { name: 'app.iconPicker.ok' })).toBeDisabled()
  await expect.element(page.getByRole('button', { name: 'common.imageInput.browse' })).toBeVisible()
  await expect
    .element(page.getByRole('button', { name: 'common.imageInput.browse' }))
    .toHaveAccessibleDescription(
      'common.imageInput.supportedFormats common.imageUploader.uploadFromComputerReadError',
    )
  await uploadImage(createGifFile())
  await expect.element(page.getByRole('alert')).not.toBeInTheDocument()
  await page.getByRole('button', { name: 'app.iconPicker.ok' }).click()
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  await expect
    .element(page.getByRole('status', { name: 'Saved icon' }))
    .toMatchTextContent(fileId('saved-image'))
})

it('accepts an external file drop on nested content without consuming text drags', async () => {
  await page.viewport(900, 700)
  function DropOwner() {
    const [outside, setOutside] = useState('No outside drop')
    const [file, setFile] = useState('No selected file')
    return (
      <>
        <button
          type="button"
          draggable
          onDragStart={(event) => event.dataTransfer.setData('text/plain', 'Dragged text')}
        >
          Drag text
        </button>
        <div
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) =>
            setOutside(event.dataTransfer.getData('text/plain') || 'Outside file drop')
          }
        >
          <ImageIconInput
            onChange={(value) =>
              setFile(value?.type === 'file' ? value.file.name : 'No selected file')
            }
          />
        </div>
        <output aria-label="Outside drop">{outside}</output>
        <output aria-label="Selected file">{file}</output>
      </>
    )
  }
  await render(<DropOwner />)
  const target = page.getByRole('button', { name: 'common.imageInput.browse' })
  await userEvent.dragAndDrop(page.getByRole('button', { name: 'Drag text' }), target)
  await expect
    .element(page.getByRole('status', { name: 'Outside drop' }))
    .toHaveTextContent('Dragged text')
  await expect.element(target).toBeVisible()
  await dropFixtureFile(target, 'test/fixtures/media/preview.gif')
  await expect
    .element(page.getByRole('status', { name: 'Selected file' }))
    .toHaveTextContent('preview.gif')
  const image = page.getByRole('img', { name: 'app.iconPicker.image' })
  await expect.element(image).toBeVisible()
  await expect.poll(() => (image.element() as HTMLImageElement).naturalWidth).toBe(1)
  await expect
    .element(page.getByRole('status', { name: 'Outside drop' }))
    .toHaveTextContent('Dragged text')
})

it('rejects several dropped images with the single-file count error', async () => {
  await page.viewport(640, 600)
  await openPicker()
  const target = page.getByRole('button', { name: 'common.imageInput.browse' })
  await expect.element(target).toBeVisible()
  await target.hover()
  const bounds = target.element().getBoundingClientRect()
  // Supply an OS-style payload; Chromium strips Files from page-authored drag sources.
  const fixture = `${server.config.root}/test/fixtures/media/preview.gif`
  const data = { items: [], files: [fixture, fixture], dragOperationsMask: 1 }
  for (const type of ['dragEnter', 'dragOver', 'drop'] as const) {
    await cdp().send('Input.dispatchDragEvent', {
      type,
      x: bounds.x + bounds.width / 2,
      y: bounds.y + bounds.height / 2,
      data,
    })
  }
  await expect
    .element(page.getByRole('alert'))
    .toHaveTextContent('datasetCreation.stepOne.uploader.validation.count')
  await expect
    .element(page.getByRole('img', { name: 'app.iconPicker.image' }))
    .not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: 'app.iconPicker.ok' })).toBeDisabled()
})

it('keeps the crop position after a visit to another tab', async () => {
  await page.viewport(640, 600)
  await openPicker()
  await uploadImage(await createImageFile())
  const crop = page.getByRole('group', { name: 'app.iconPicker.crop' })
  await expect.element(crop).toBeVisible()
  await expect.element(page.getByRole('button', { name: 'app.iconPicker.ok' })).toBeEnabled()
  const imageLeft = () => {
    const image = crop.element().closest('[data-testid="image-drop"]')!.querySelector('img')!
    return image.getBoundingClientRect().left
  }
  const centered = imageLeft()
  ;(crop.element() as HTMLElement).focus()
  await userEvent.keyboard('{ArrowRight>5/}')
  await expect.poll(imageLeft).not.toBe(centered)
  const moved = imageLeft()

  await page.getByRole('tab', { name: 'app.iconPicker.emoji' }).click()
  await expect.element(crop).not.toBeInTheDocument()
  // The cropper hears about a size change from its ResizeObserver, within a frame.
  await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  await page.getByRole('tab', { name: 'app.iconPicker.image' }).click()
  await expect.element(crop).toBeVisible()
  expect(imageLeft()).toBe(moved)
})

it('reports an edit when the user changes the crop, not when the crop area is resized', async () => {
  const onChange = vi.fn()
  const onEdit = vi.fn()
  const view = (height: number) => (
    <div style={{ width: 320, height, display: 'flex' }}>
      <ImageIconInput className="flex-1" onChange={onChange} onEdit={onEdit} />
    </div>
  )
  const { rerender } = await render(view(420))
  await uploadImage(await createImageFile())
  const crop = page.getByRole('group', { name: 'app.iconPicker.crop' })
  await expect.element(crop).toBeVisible()
  await expect
    .poll(() => onChange.mock.lastCall?.[0])
    .toEqual(expect.objectContaining({ type: 'crop' }))
  onChange.mockClear()
  onEdit.mockClear()

  // The cropper reports a resize after a delay, so run that delay instead of waiting for it.
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  const area = page.getByTestId('image-drop').element()
  const before = area.clientHeight
  await rerender(view(360))
  await new Promise((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve))),
  )
  expect(area.clientHeight).toBeLessThan(before)
  vi.runAllTimers()
  vi.useRealTimers()
  expect(onChange).toHaveBeenCalled()
  expect(onEdit).not.toHaveBeenCalled()

  ;(crop.element() as HTMLElement).focus()
  await userEvent.keyboard('{ArrowRight}')
  await expect.poll(() => onEdit.mock.calls.length).toBe(1)
})
