import type { FileDropProps } from '..'
import { createPortal } from 'react-dom'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { FileDrop, FileDropTrigger } from '..'

const csv = (name = 'data.csv') => new File(['a,b'], name, { type: 'text/csv' })

// Browsers do not let scripts start an OS file drag, so these dispatch real DragEvents carrying
// a real DataTransfer, which is what the page receives from one.
function dispatchDrag(target: Element, type: string, data: File[] | string) {
  const dataTransfer = new DataTransfer()
  if (typeof data === 'string') dataTransfer.setData('text/plain', data)
  else data.forEach((file) => dataTransfer.items.add(file))
  const event = new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer })
  target.dispatchEvent(event)
  return event
}

async function renderDrop(props: Partial<FileDropProps> = {}) {
  const onFileSelect = vi.fn()
  const onFilesReject = vi.fn()
  const screen = await render(
    <FileDrop
      accept=".csv"
      onFileSelect={onFileSelect}
      onFilesReject={onFilesReject}
      render={<section aria-label="Upload area" />}
      {...(props as object)}
    >
      <p>
        Drop a CSV or <FileDropTrigger>browse</FileDropTrigger>
      </p>
    </FileDrop>,
  )
  const area = screen.getByRole('region', { name: 'Upload area' })
  await expect.element(area).toBeVisible()
  return { screen, area, onFileSelect, onFilesReject }
}

it('stays highlighted while a file drag moves across its children', async () => {
  const { screen, area } = await renderDrop()
  const root = area.element()
  const child = screen.getByText(/Drop a CSV/).element()

  dispatchDrag(root, 'dragenter', [csv()])
  dispatchDrag(child, 'dragenter', [csv()])
  dispatchDrag(root, 'dragleave', [csv()])
  await expect.element(area).toHaveAttribute('data-dragging')

  dispatchDrag(child, 'dragleave', [csv()])
  await expect.element(area).not.toHaveAttribute('data-dragging')
})

it('lets drags without files pass through', async () => {
  const { area } = await renderDrop()
  const enter = dispatchDrag(area.element(), 'dragenter', 'selected text')
  const over = dispatchDrag(area.element(), 'dragover', 'selected text')

  expect(enter.defaultPrevented).toBe(false)
  expect(over.defaultPrevented).toBe(false)
  await expect.element(area).not.toHaveAttribute('data-dragging')
})

it('delivers one accepted file and reports wrong types and extra files', async () => {
  const { area, onFileSelect, onFilesReject } = await renderDrop()
  const file = csv()
  const text = new File(['x'], 'notes.txt', { type: 'text/plain' })

  dispatchDrag(area.element(), 'drop', [file])
  expect(onFileSelect).toHaveBeenCalledWith(
    file,
    expect.objectContaining({ reason: 'drop', event: expect.any(DragEvent) }),
  )

  dispatchDrag(area.element(), 'drop', [text])
  expect(onFilesReject).toHaveBeenLastCalledWith(
    [{ file: text, reason: 'type' }],
    expect.objectContaining({ reason: 'drop' }),
  )

  const pair = [csv('a.csv'), csv('b.csv')]
  dispatchDrag(area.element(), 'drop', pair)
  expect(onFilesReject).toHaveBeenLastCalledWith(
    pair.map((item) => ({ file: item, reason: 'count' })),
    expect.objectContaining({ reason: 'drop' }),
  )
  expect(onFileSelect).toHaveBeenCalledTimes(1)
})

it('accepts up to maxFiles when multiple and reports the rest', async () => {
  const onFilesSelect = vi.fn()
  const { area, onFilesReject } = await renderDrop({ multiple: true, maxFiles: 2, onFilesSelect })
  const files = [csv('a.csv'), csv('b.csv'), csv('c.csv')]

  dispatchDrag(area.element(), 'drop', files)

  expect(onFilesSelect).toHaveBeenCalledWith(files.slice(0, 2), expect.anything())
  expect(onFilesReject).toHaveBeenCalledWith(
    [{ file: files[2], reason: 'count' }],
    expect.anything(),
  )
})

it('offers a keyboard reachable picker that accepts the same file twice', async () => {
  const { screen, area, onFileSelect } = await renderDrop()
  const trigger = screen.getByRole('button', { name: 'browse' })
  await userEvent.tab()
  await expect.element(trigger).toHaveFocus()

  // The picker itself is native UI; files arrive through the hidden input it fills.
  const input = area.element().querySelector<HTMLInputElement>('input[type="file"]')!
  const file = csv()
  await userEvent.upload(input, file)
  await userEvent.upload(input, file)

  expect(onFileSelect).toHaveBeenCalledTimes(2)
  expect(onFileSelect).toHaveBeenLastCalledWith(
    file,
    expect.objectContaining({ reason: 'input-change' }),
  )
})

it('refuses drops and disables the picker when disabled', async () => {
  const { screen, area, onFileSelect } = await renderDrop({ disabled: true })

  dispatchDrag(area.element(), 'dragenter', [csv()])
  const over = dispatchDrag(area.element(), 'dragover', [csv()])
  dispatchDrag(area.element(), 'drop', [csv()])

  expect(over.dataTransfer?.dropEffect).toBe('none')
  await expect.element(area).not.toHaveAttribute('data-dragging')
  await expect.element(screen.getByRole('button', { name: 'browse' })).toBeDisabled()
  expect(onFileSelect).not.toHaveBeenCalled()
})

it('keeps a drop inside a nested drop area from reaching the outer one', async () => {
  const outer = vi.fn()
  const inner = vi.fn()
  const screen = await render(
    <FileDrop onFileSelect={outer} render={<section aria-label="Outer" />}>
      <FileDrop onFileSelect={inner} render={<section aria-label="Inner" />} />
    </FileDrop>,
  )
  dispatchDrag(screen.getByRole('region', { name: 'Inner' }).element(), 'drop', [csv()])

  expect(inner).toHaveBeenCalledTimes(1)
  expect(outer).not.toHaveBeenCalled()
})

it('ignores drops inside content portalled out of it', async () => {
  const onFileSelect = vi.fn()
  const screen = await render(
    <FileDrop onFileSelect={onFileSelect} render={<section aria-label="Page" />}>
      {createPortal(<section aria-label="Dialog">Dialog body</section>, document.body)}
    </FileDrop>,
  )
  const dialog = screen.getByRole('region', { name: 'Dialog' })
  await expect.element(dialog).toBeVisible()

  const over = dispatchDrag(dialog.element(), 'dragover', [csv()])
  dispatchDrag(dialog.element(), 'drop', [csv()])

  expect(over.defaultPrevented).toBe(false)
  expect(onFileSelect).not.toHaveBeenCalled()
})
