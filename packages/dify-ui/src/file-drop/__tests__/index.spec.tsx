import type { FileDropEventDetails, FileDropProps, FileDropRejection } from '..'
import * as React from 'react'
import * as ReactDOM from 'react-dom'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { FileDrop, FileDropTrigger } from '..'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'

const csv = (name = 'data.csv') => new File(['a,b'], name, { type: 'text/csv' })

// Browsers do not let scripts start an OS file drag, so these dispatch real DragEvents carrying
// a real DataTransfer, which is what the page receives from one.
function dispatchDrag(
  target: Element,
  type: string,
  data: File[] | string,
  init?: { relatedTarget?: EventTarget | null },
) {
  const dataTransfer = new DataTransfer()
  if (typeof data === 'string') dataTransfer.setData('text/plain', data)
  else data.forEach((file) => dataTransfer.items.add(file))
  const event = new DragEvent(type, {
    bubbles: true,
    cancelable: true,
    dataTransfer,
    relatedTarget: init?.relatedTarget ?? null,
  })
  target.dispatchEvent(event)
  return event
}

async function renderArea(props: FileDropProps) {
  const screen = await render(
    <FileDrop render={<section aria-label="Upload area" />} {...props}>
      <p>
        Drop a CSV or <FileDropTrigger>browse</FileDropTrigger>
      </p>
    </FileDrop>,
  )
  const area = screen.getByRole('region', { name: 'Upload area' })
  await expect.element(area).toBeVisible()
  return { screen, area }
}

type SingleDropOverrides = Partial<
  Omit<Extract<FileDropProps, { onFileSelect: unknown }>, 'children'>
>
type MultiDropOverrides = Partial<
  Omit<Extract<FileDropProps, { onFilesSelect: unknown; validate?: true }>, 'children'>
>

async function renderDrop(props: SingleDropOverrides = {}) {
  const onFileSelect = vi.fn<(file: File, eventDetails: FileDropEventDetails) => void>()
  const onFilesReject =
    vi.fn<(rejections: FileDropRejection[], eventDetails: FileDropEventDetails) => void>()
  const rendered = await renderArea({ accept: '.csv', onFileSelect, onFilesReject, ...props })
  return { ...rendered, onFileSelect, onFilesReject }
}

async function renderMultiDrop(props: MultiDropOverrides = {}) {
  const onFilesSelect = vi.fn<(files: File[], eventDetails: FileDropEventDetails) => void>()
  const onFilesReject =
    vi.fn<(rejections: FileDropRejection[], eventDetails: FileDropEventDetails) => void>()
  const rendered = await renderArea({
    accept: '.csv',
    multiple: true,
    onFilesSelect,
    onFilesReject,
    ...props,
  })
  return { ...rendered, onFilesSelect, onFilesReject }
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

it('claims a file drag over it so the browser allows the drop', async () => {
  const { area } = await renderDrop()
  const over = dispatchDrag(area.element(), 'dragover', [csv()])

  expect(over.defaultPrevented).toBe(true)
})

it('marks its trigger while a file drag is over the area', async () => {
  const { screen, area } = await renderDrop()
  const trigger = screen.getByRole('button', { name: 'browse' })

  dispatchDrag(area.element(), 'dragenter', [csv()])
  await expect.element(trigger).toHaveAttribute('data-dragging')

  dispatchDrag(area.element(), 'drop', [csv()])
  await expect.element(trigger).not.toHaveAttribute('data-dragging')
})

it('lets drags without files pass through', async () => {
  const { area } = await renderDrop()
  const enter = dispatchDrag(area.element(), 'dragenter', 'selected text')
  const over = dispatchDrag(area.element(), 'dragover', 'selected text')
  const emptyOver = new DragEvent('dragover', { bubbles: true, cancelable: true })
  area.element().dispatchEvent(emptyOver)

  expect(enter.defaultPrevented).toBe(false)
  expect(over.defaultPrevented).toBe(false)
  expect(emptyOver.defaultPrevented).toBe(false)
  await expect.element(area).not.toHaveAttribute('data-dragging')
})

it('delivers one accepted file and reports wrong types and extra files', async () => {
  const { area, onFileSelect, onFilesReject } = await renderDrop()
  const file = csv()
  const text = new File(['x'], 'notes.txt', { type: 'text/plain' })

  dispatchDrag(area.element(), 'drop', [file])
  expect(onFileSelect).toHaveBeenCalledWith(file, expect.objectContaining({ reason: 'drop' }))
  expect(onFileSelect.mock.calls[0]?.[1].event).toBeInstanceOf(DragEvent)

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

  const mixed = [csv('ok.csv'), text]
  dispatchDrag(area.element(), 'drop', mixed)
  expect(onFilesReject).toHaveBeenLastCalledWith(
    mixed.map((item) => ({ file: item, reason: 'count' })),
    expect.objectContaining({ reason: 'drop' }),
  )
  expect(onFileSelect).toHaveBeenCalledTimes(1)
})

it('reports a mixed drop after delivering its accepted part', async () => {
  const calls: string[] = []
  const onFilesSelect = vi.fn(() => calls.push('select'))
  const onFilesReject = vi.fn(() => calls.push('reject'))
  const { area } = await renderMultiDrop({ onFilesSelect, onFilesReject })
  const files = [new File(['x'], 'notes.txt', { type: 'text/plain' }), csv()]

  dispatchDrag(area.element(), 'drop', files)

  expect(calls).toEqual(['select', 'reject'])
  expect(onFilesSelect).toHaveBeenCalledWith(
    [files[1]],
    expect.objectContaining({ reason: 'drop' }),
  )
  expect(onFilesReject).toHaveBeenCalledWith(
    [{ file: files[0], reason: 'type' }],
    expect.objectContaining({ reason: 'drop' }),
  )
})

it('accepts up to maxFiles when multiple and reports the rest', async () => {
  const { area, onFilesSelect, onFilesReject } = await renderMultiDrop({ maxFiles: 2 })
  const files = [csv('a.csv'), csv('b.csv'), csv('c.csv')]

  dispatchDrag(area.element(), 'drop', files)

  expect(onFilesSelect).toHaveBeenCalledWith(
    files.slice(0, 2),
    expect.objectContaining({ reason: 'drop' }),
  )
  expect(onFilesSelect.mock.calls[0]?.[1].event).toBeInstanceOf(DragEvent)
  expect(onFilesReject).toHaveBeenCalledWith(
    [{ file: files[2], reason: 'count' }],
    expect.objectContaining({ reason: 'drop' }),
  )
  expect(onFilesReject.mock.calls[0]?.[1].event).toBeInstanceOf(DragEvent)
})

it('opens the picker from its trigger and keeps the hidden input out of the tab order', async () => {
  const onFileSelect = vi.fn()
  const screen = await render(
    <React.Fragment>
      <FileDrop onFileSelect={onFileSelect} render={<section aria-label="Upload area" />}>
        <FileDropTrigger>browse</FileDropTrigger>
      </FileDrop>
      <button type="button">After</button>
    </React.Fragment>,
  )
  const area = screen.getByRole('region', { name: 'Upload area' })
  await expect.element(area).toBeVisible()
  const input = area.element().querySelector<HTMLInputElement>('input[type="file"]')!
  const pickerOpenings = vi.fn((event: Event) => event.preventDefault())
  input.addEventListener('click', pickerOpenings)

  await userEvent.tab()
  const trigger = screen.getByRole('button', { name: 'browse' })
  await expect.element(trigger).toHaveFocus()
  expect(getComputedStyle(trigger.element()).outlineStyle).toBe('solid')
  await userEvent.keyboard('{Enter}')
  expect(pickerOpenings).toHaveBeenCalledTimes(1)

  await userEvent.tab()
  await expect.element(screen.getByRole('button', { name: 'After' })).toHaveFocus()
})

it('supports non-native trigger elements with button semantics and keyboard activation', async () => {
  const onFileSelect = vi.fn()
  const screen = await render(
    <React.Fragment>
      <FileDrop onFileSelect={onFileSelect} render={<section aria-label="Upload area" />}>
        <FileDropTrigger nativeButton={false} render={<span />}>
          browse
        </FileDropTrigger>
      </FileDrop>
      <button type="button">After</button>
    </React.Fragment>,
  )
  const area = screen.getByRole('region', { name: 'Upload area' })
  const input = area.element().querySelector<HTMLInputElement>('input[type="file"]')!
  const pickerOpenings = vi.fn((event: Event) => event.preventDefault())
  input.addEventListener('click', pickerOpenings)

  const trigger = screen.getByRole('button', { name: 'browse' })
  await expect.element(trigger).not.toHaveAttribute('type')
  await expect.element(trigger).not.toHaveAttribute('disabled')

  await userEvent.tab()
  await expect.element(trigger).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await userEvent.keyboard(' ')
  expect(pickerOpenings).toHaveBeenCalledTimes(2)

  await screen.rerender(
    <React.Fragment>
      <FileDrop onFileSelect={onFileSelect} render={<section aria-label="Upload area" />}>
        <FileDropTrigger disabled nativeButton={false} render={<span />}>
          browse
        </FileDropTrigger>
      </FileDrop>
      <button type="button">After</button>
    </React.Fragment>,
  )
  await expect.element(trigger).toHaveAttribute('aria-disabled', 'true')
  await expect.element(trigger).toHaveAttribute('data-disabled')
  await expect.element(trigger).not.toHaveAttribute('disabled')
  expect(getComputedStyle(trigger.element()).cursor).toBe('not-allowed')
  await trigger.click({ force: true })
  expect(pickerOpenings).toHaveBeenCalledTimes(2)
})

it('supports Button composition and state style callbacks on FileDrop and FileDropTrigger', async () => {
  const screen = await render(
    <FileDrop
      onFileSelect={vi.fn()}
      render={<section aria-label="Upload area" />}
      style={(state) => ({ outlineWidth: state.dragging ? '2px' : '0px' })}
    >
      <FileDropTrigger
        render={<Button variant="secondary" />}
        style={(state) => ({ opacity: state.dragging ? 0.5 : 1 })}
      >
        Choose file
      </FileDropTrigger>
    </FileDrop>,
  )
  const area = screen.getByRole('region', { name: 'Upload area' })
  const trigger = screen.getByRole('button', { name: 'Choose file' })

  expect(getComputedStyle(trigger.element()).opacity).toBe('1')
  dispatchDrag(area.element(), 'dragenter', [csv()])
  await expect.element(area).toHaveAttribute('data-dragging')
  expect(getComputedStyle(area.element()).outlineWidth).toBe('2px')
  expect(getComputedStyle(trigger.element()).opacity).toBe('0.5')
})

it('applies the same rules to picked files and lets the same file be picked again', async () => {
  const onChange = vi.fn()
  const { area, onFileSelect, onFilesReject } = await renderDrop({ onChange })
  // The picker itself is native UI; files arrive through the hidden input it fills.
  const input = area.element().querySelector<HTMLInputElement>('input[type="file"]')!
  const file = csv()
  const text = new File(['x'], 'notes.txt', { type: 'text/plain' })

  await userEvent.upload(input, file)
  await userEvent.upload(input, file)
  expect(onFileSelect).toHaveBeenCalledTimes(2)
  expect(onFileSelect).toHaveBeenLastCalledWith(
    file,
    expect.objectContaining({ reason: 'input-change' }),
  )
  expect(input.value).toBe('')
  expect(onChange).not.toHaveBeenCalled()

  await userEvent.upload(input, text)
  expect(onFilesReject).toHaveBeenLastCalledWith(
    [{ file: text, reason: 'type' }],
    expect.objectContaining({ reason: 'input-change' }),
  )
})

it('clears the highlight when the child under the pointer is removed mid-drag', async () => {
  function Area({ showChild }: { showChild: boolean }) {
    return (
      <FileDrop onFileSelect={vi.fn()} render={<section aria-label="Upload area" />}>
        <p>Drop here</p>
        {showChild && <p>Transient</p>}
      </FileDrop>
    )
  }
  const screen = await render(<Area showChild />)
  const area = screen.getByRole('region', { name: 'Upload area' })
  await expect.element(area).toBeVisible()

  dispatchDrag(area.element(), 'dragenter', [csv()])
  dispatchDrag(screen.getByText('Transient').element(), 'dragenter', [csv()])
  await expect.element(area).toHaveAttribute('data-dragging')
  await screen.rerender(<Area showChild={false} />)
  dispatchDrag(area.element(), 'dragleave', [csv()])
  await expect.element(area).not.toHaveAttribute('data-dragging')
})

it('clears the highlight when dragleave moves to an element outside the drop area', async () => {
  const screen = await render(
    <React.Fragment>
      <FileDrop onFileSelect={vi.fn()} render={<section aria-label="Upload area" />}>
        <p>Child</p>
      </FileDrop>
      <p>Outside</p>
    </React.Fragment>,
  )
  const area = screen.getByRole('region', { name: 'Upload area' })
  await expect.element(area).toBeVisible()
  const child = screen.getByText('Child').element()

  dispatchDrag(area.element(), 'dragenter', [csv()])
  dispatchDrag(child, 'dragenter', [csv()])
  await expect.element(area).toHaveAttribute('data-dragging')
  dispatchDrag(child, 'dragleave', [csv()], {
    relatedTarget: screen.getByText('Outside').element(),
  })
  await expect.element(area).not.toHaveAttribute('data-dragging')
})

it('refuses drops and disables the picker when disabled', async () => {
  const { screen, area, onFileSelect } = await renderDrop({ disabled: true })

  dispatchDrag(area.element(), 'dragenter', [csv()])
  const over = dispatchDrag(area.element(), 'dragover', [csv()])
  dispatchDrag(area.element(), 'drop', [csv()])

  const input = area.element().querySelector<HTMLInputElement>('input[type="file"]')!
  const transfer = new DataTransfer()
  transfer.items.add(csv())
  input.files = transfer.files
  input.dispatchEvent(new Event('change', { bubbles: true }))

  expect(over.defaultPrevented).toBe(true)
  expect(input.value).toBe('')
  await expect.element(area).toHaveAttribute('data-disabled')
  await expect.element(area).not.toHaveAttribute('data-dragging')
  const trigger = screen.getByRole('button', { name: 'browse' })
  await expect.element(trigger).toBeDisabled()
  await expect.element(trigger).toHaveAttribute('data-disabled')
  expect(onFileSelect).not.toHaveBeenCalled()
})

it('does not restore a stale highlight when disabled mid-drag and later re-enabled', async () => {
  function Area({ disabled }: { disabled: boolean }) {
    return (
      <FileDrop
        disabled={disabled}
        onFileSelect={vi.fn()}
        render={<section aria-label="Upload area" />}
      >
        <p>Drop here</p>
      </FileDrop>
    )
  }
  const screen = await render(<Area disabled={false} />)
  const area = screen.getByRole('region', { name: 'Upload area' })
  await expect.element(area).toBeVisible()

  dispatchDrag(area.element(), 'dragenter', [csv()])
  await expect.element(area).toHaveAttribute('data-dragging')
  await screen.rerender(<Area disabled />)
  await expect.element(area).not.toHaveAttribute('data-dragging')
  await screen.rerender(<Area disabled={false} />)
  await expect.element(area).not.toHaveAttribute('data-dragging')

  const child = screen.getByText('Drop here').element()
  dispatchDrag(child, 'dragenter', [csv()])
  await expect.element(area).toHaveAttribute('data-dragging')
  dispatchDrag(child, 'dragleave', [csv()])
  await expect.element(area).not.toHaveAttribute('data-dragging')
})

it('keeps trigger-level disabled independent and enforces root disabled over trigger', async () => {
  const onFileSelect = vi.fn()
  const screen = await render(
    <FileDrop onFileSelect={onFileSelect} render={<section aria-label="Upload area" />}>
      <FileDropTrigger disabled nativeButton={false} render={<span />}>
        browse
      </FileDropTrigger>
    </FileDrop>,
  )
  const area = screen.getByRole('region', { name: 'Upload area' })
  await expect.element(area).toBeVisible()
  const pickerOpenings = vi.fn((event: Event) => event.preventDefault())
  area.element().querySelector('input[type="file"]')!.addEventListener('click', pickerOpenings)

  const trigger = screen.getByRole('button', { name: 'browse' })
  await expect.element(trigger).toHaveAttribute('data-disabled')
  await expect.element(trigger).toHaveAttribute('aria-disabled', 'true')
  await trigger.click({ force: true })
  expect(pickerOpenings).not.toHaveBeenCalled()
  dispatchDrag(area.element(), 'drop', [csv()])
  expect(onFileSelect).toHaveBeenCalledTimes(1)

  await screen.rerender(
    <FileDrop disabled onFileSelect={onFileSelect} render={<section aria-label="Upload area" />}>
      <FileDropTrigger disabled={false}>browse</FileDropTrigger>
    </FileDrop>,
  )
  await expect.element(screen.getByRole('button', { name: 'browse' })).toBeDisabled()
})

it('keeps a drop inside a nested drop area from reaching the outer one', async () => {
  const outer = vi.fn()
  const inner = vi.fn()
  const screen = await render(
    <FileDrop onFileSelect={outer} render={<section aria-label="Outer" />}>
      <FileDrop onFileSelect={inner} render={<section aria-label="Inner" />}>
        <p>Inner drop</p>
      </FileDrop>
    </FileDrop>,
  )
  const innerArea = screen.getByRole('region', { name: 'Inner' })
  await expect.element(innerArea).toBeVisible()
  dispatchDrag(innerArea.element(), 'drop', [csv()])

  expect(inner).toHaveBeenCalledTimes(1)
  expect(outer).not.toHaveBeenCalled()
})

it('ignores drops inside content portalled out of it', async () => {
  const onFileSelect = vi.fn()
  const screen = await render(
    <FileDrop onFileSelect={onFileSelect} render={<section aria-label="Page" />}>
      {ReactDOM.createPortal(<section aria-label="Dialog">Dialog body</section>, document.body)}
    </FileDrop>,
  )
  const dialog = screen.getByRole('region', { name: 'Dialog' })
  await expect.element(dialog).toBeVisible()

  const over = dispatchDrag(dialog.element(), 'dragover', [csv()])
  dispatchDrag(dialog.element(), 'drop', [csv()])

  expect(over.defaultPrevented).toBe(false)
  expect(onFileSelect).not.toHaveBeenCalled()
})

it('skips dropped directories when expandDirectories is off', async () => {
  const onFilesSelect = vi.fn()
  const { area } = await renderArea({ multiple: true, onFilesSelect })
  const loose = csv('loose.csv')
  const event = new DragEvent('drop', { bubbles: true, cancelable: true })
  Object.defineProperty(event, 'dataTransfer', {
    value: {
      types: ['Files'],
      files: [new File([], 'docs'), loose],
      items: [
        {
          kind: 'file',
          webkitGetAsEntry: () => ({ isFile: false, isDirectory: true, name: 'docs' }),
          getAsFile: () => new File([], 'docs'),
        },
        {
          kind: 'file',
          webkitGetAsEntry: () => ({ isFile: true, isDirectory: false, name: 'loose.csv' }),
          getAsFile: () => loose,
        },
      ],
    },
  })

  area.element().dispatchEvent(event)
  expect(onFilesSelect).toHaveBeenCalledWith([loose], expect.objectContaining({ reason: 'drop' }))
})

it.each([
  { label: 'zero (multiple)', multiple: true, maxFiles: 0, files: [csv('a.csv'), csv('b.csv')] },
  { label: 'negative', multiple: true, maxFiles: -1, files: [csv('a.csv'), csv('b.csv')] },
  { label: 'NaN', multiple: true, maxFiles: Number.NaN, files: [csv('a.csv'), csv('b.csv')] },
  { label: 'zero (single)', multiple: false, maxFiles: 0, files: [csv('a.csv')] },
])('rejects all files when maxFiles is $label', async ({ multiple, maxFiles, files }) => {
  const { area, onFilesSelect, onFilesReject } = await renderMultiDrop({ multiple, maxFiles })

  dispatchDrag(area.element(), 'drop', files)

  expect(onFilesSelect).not.toHaveBeenCalled()
  expect(onFilesReject).toHaveBeenCalledWith(
    files.map((file) => ({ file, reason: 'count' })),
    expect.objectContaining({ reason: 'drop' }),
  )
})

it('passes every file through without filtering when validate is false', async () => {
  const onFilesSelect = vi.fn()
  const { area } = await renderArea({ accept: '.csv', validate: false, onFilesSelect })
  const input = area.element().querySelector<HTMLInputElement>('input[type="file"]')!
  expect(input).toHaveAttribute('accept', '.csv')

  const files = [csv('a.csv'), new File(['x'], 'notes.txt', { type: 'text/plain' })]
  dispatchDrag(area.element(), 'drop', files)
  expect(onFilesSelect).toHaveBeenCalledWith(files, expect.objectContaining({ reason: 'drop' }))
})

it('reads dropped items when expanding directories and applies the same rules', async () => {
  const { area, onFilesSelect, onFilesReject } = await renderMultiDrop({ expandDirectories: true })
  // Items added by a script have no file system entry, so they are read as plain files.
  const files = [csv(), new File(['x'], 'notes.txt', { type: 'text/plain' })]

  dispatchDrag(area.element(), 'drop', files)
  await vi.waitFor(() =>
    expect(onFilesSelect).toHaveBeenCalledWith(
      [files[0]],
      expect.objectContaining({ reason: 'drop' }),
    ),
  )
  expect(onFilesReject).toHaveBeenCalledWith(
    [{ file: files[1], reason: 'type' }],
    expect.objectContaining({ reason: 'drop' }),
  )
})

it('ignores async directory expansion if unmounted or disabled before it resolves', async () => {
  let resolveFile!: (file: File) => void
  const deferredEntry = {
    isFile: true,
    isDirectory: false,
    name: 'data.csv',
    file: (resolve: (file: File) => void) => {
      resolveFile = resolve
    },
  }
  const dispatchDeferredDrop = (target: Element) => {
    const event = new DragEvent('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(event, 'dataTransfer', {
      value: {
        types: ['Files'],
        files: [],
        items: [{ kind: 'file', webkitGetAsEntry: () => deferredEntry, getAsFile: () => null }],
      },
    })
    target.dispatchEvent(event)
  }
  const flushAsync = () => new Promise<void>((resolve) => setTimeout(resolve, 0))
  const onFilesSelect = vi.fn()
  function Area({ disabled = false }: { disabled?: boolean }) {
    return (
      <FileDrop
        accept=".csv"
        multiple
        disabled={disabled}
        expandDirectories
        onFilesSelect={onFilesSelect}
        render={<section aria-label="Upload area" />}
      >
        <p>Drop folder</p>
      </FileDrop>
    )
  }
  const screen = await render(<Area />)
  const area = screen.getByRole('region', { name: 'Upload area' })
  await expect.element(area).toBeVisible()

  const first = csv('first.csv')
  dispatchDeferredDrop(area.element())
  resolveFile(first)
  await vi.waitFor(() => expect(onFilesSelect).toHaveBeenCalledWith([first], expect.any(Object)))

  dispatchDeferredDrop(area.element())
  await screen.rerender(<Area disabled />)
  await screen.rerender(<Area disabled={false} />)
  resolveFile(csv('late-after-disable-cycle.csv'))
  await flushAsync()
  expect(onFilesSelect).toHaveBeenCalledTimes(1)

  dispatchDeferredDrop(area.element())
  await screen.unmount()
  resolveFile(csv('late-unmounted.csv'))
  await flushAsync()
  expect(onFilesSelect).toHaveBeenCalledTimes(1)
})

describe('accessibility', () => {
  it('has no axe violations across section, group, default div, and disabled patterns in light and dark themes', async () => {
    await expectA11yThemes(() => (
      <div className="flex w-96 flex-col gap-4">
        <FileDrop
          accept=".csv"
          onFileSelect={() => {}}
          render={<section aria-label="CSV upload area" />}
          className="rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center"
        >
          <p className="system-sm-regular text-text-secondary">
            Drag and drop a CSV file here, or{' '}
            <FileDropTrigger
              aria-describedby="csv-hint"
              className="rounded-sm system-sm-medium text-text-accent hover:underline"
            >
              browse
            </FileDropTrigger>
          </p>
          <p id="csv-hint" className="system-xs-regular text-text-tertiary">
            CSV up to 15 MB.
          </p>
        </FileDrop>

        <FileDrop
          accept="image/*"
          onFileSelect={() => {}}
          role="group"
          aria-label="Image upload area"
          className="rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center"
        >
          <p className="system-sm-regular text-text-secondary">Drop an image here to preview</p>
          <FileDropTrigger render={<Button variant="secondary" size="small" />}>
            Upload image
          </FileDropTrigger>
        </FileDrop>

        <FileDrop
          accept=".pdf"
          onFileSelect={() => {}}
          className="rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center"
        >
          <p id="pdf-hint" className="system-sm-regular text-text-secondary">
            Drop a PDF package here
          </p>
          <FileDropTrigger render={<Button size="small" />} aria-describedby="pdf-hint">
            Choose package
          </FileDropTrigger>
        </FileDrop>

        <FileDrop
          accept=".csv"
          disabled
          onFileSelect={() => {}}
          role="group"
          aria-label="Disabled upload area"
          className="rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center"
        >
          <p className="system-sm-regular text-text-secondary">
            Uploads are unavailable right now.{' '}
            <FileDropTrigger className="rounded-sm system-sm-medium text-text-accent">
              Browse
            </FileDropTrigger>
          </p>
        </FileDrop>
      </div>
    ))
  })
})
