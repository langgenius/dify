import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import RunBatch from '../index'

vi.mock('react-papaparse', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-papaparse')>()),
  useCSVDownloader: () => ({
    CSVDownloader: ({ children }: { children: React.ReactNode }) => <>{children}</>,
    Type: { Link: 'link' },
  }),
}))

afterEach(() => {
  toast.dismiss()
})

const renderRunBatch = () => {
  const onSend = vi.fn()
  const view = render(
    <>
      <RunBatch vars={[{ name: 'prompt' }]} onSend={onSend} isAllFinished />
      <AppToaster timeout={0} />
    </>,
  )
  return { ...view, onSend }
}

const csv = (name: string) => new File(['prompt\nFirst'], name, { type: 'text/csv' })
const dropFiles = (files: File[]) =>
  fireEvent.drop(screen.getByRole('button', { name: /share\.generation\.browse/ }), {
    dataTransfer: { types: ['Files'], files },
  })

it('rejects a dropped file that is not a CSV', async () => {
  renderRunBatch()
  dropFiles([new File(['hello'], 'notes.txt', { type: 'text/plain' })])
  expect(await screen.findByText('common.fileUploader.fileExtensionNotSupport')).toBeVisible()
  expect(screen.getByRole('button', { name: 'share.generation.run' })).toBeDisabled()
})

it('rejects several dropped CSV files as a whole', async () => {
  renderRunBatch()
  dropFiles([csv('first.csv'), csv('second.csv')])
  expect(await screen.findByText('datasetCreation.stepOne.uploader.validation.count')).toBeVisible()
  expect(screen.getByRole('button', { name: 'share.generation.run' })).toBeDisabled()
})

it('keeps files dragged outside the drop area from opening in the page while mounted', () => {
  const { unmount } = renderRunBatch()
  const fileDrag = { dataTransfer: { types: ['Files'] } }
  const textDrag = { dataTransfer: { types: ['text/plain'] } }
  expect(fireEvent.dragOver(document, fileDrag)).toBe(false)
  expect(fireEvent.drop(document, fileDrag)).toBe(false)
  expect(fireEvent.dragOver(document, textDrag)).toBe(true)
  expect(fireEvent.drop(document, textDrag)).toBe(true)

  unmount()
  expect(fireEvent.dragOver(document, fileDrag)).toBe(true)
  expect(fireEvent.drop(document, fileDrag)).toBe(true)
})

it('runs parsed CSV rows only after a file is accepted and the previous batch has finished', async () => {
  const user = userEvent.setup()
  const onSend = vi.fn()
  const props = { vars: [{ name: 'prompt' }], onSend }
  const { container, rerender } = render(<RunBatch {...props} isAllFinished />)
  const run = screen.getByRole('button', { name: 'share.generation.run' })
  expect(run).toBeDisabled()
  const rows = [['prompt'], ['First'], ['Second']]
  const input = container.querySelector<HTMLInputElement>('input[type="file"]')!
  expect(input).not.toHaveAttribute('multiple')
  await user.upload(input, new File(['prompt\nFirst\nSecond'], 'rows.csv', { type: 'text/csv' }))
  await waitFor(() => expect(run).toBeEnabled())
  expect(screen.getByRole('button', { name: /rows/ })).toBeInTheDocument()
  await user.click(run)
  expect(onSend).toHaveBeenCalledExactlyOnceWith(rows)

  rerender(<RunBatch {...props} isAllFinished={false} />)
  expect(run).toBeDisabled()
  await user.click(run)
  expect(onSend).toHaveBeenCalledTimes(1)
  rerender(<RunBatch {...props} isAllFinished />)
  await user.click(run)
  expect(onSend).toHaveBeenLastCalledWith(rows)
  expect(onSend).toHaveBeenCalledTimes(2)
})
