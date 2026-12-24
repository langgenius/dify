import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import UploadRunPopover from '../upload-run-popover'

function renderUploadPopover(onUploadFile = vi.fn()) {
  return render(
    <UploadRunPopover
      open
      onOpenChange={vi.fn()}
      triggerDisabled={false}
      inputFields={[]}
      currentFileName={null}
      currentFileExtension=""
      currentFileSize=""
      isFileUploading={false}
      isRunDisabled
      isRunning={false}
      onUploadFile={onUploadFile}
      onClearUploadedFile={vi.fn()}
      onRun={vi.fn()}
    />,
  )
}

it('exposes a single named upload trigger described by its format hint and inline rejection error', async () => {
  const onUploadFile = vi.fn()
  await renderUploadPopover(onUploadFile)

  const dropzone = page.getByRole('group', { name: 'evaluation.batch.uploadTitle' })
  await expect.element(dropzone).toBeVisible()

  const trigger = dropzone.getByRole('button')
  await expect.element(trigger).toHaveAccessibleName('evaluation.batch.uploadDropzoneUploadButton')
  await expect.element(trigger).toHaveAccessibleDescription('evaluation.batch.uploadHint')

  const invalidFile = new File(['hello'], 'notes.txt', { type: 'text/plain' })
  const dataTransfer = new DataTransfer()
  dataTransfer.items.add(invalidFile)
  dropzone.element().dispatchEvent(
    new DragEvent('drop', {
      bubbles: true,
      cancelable: true,
      dataTransfer,
    }),
  )

  await expect
    .element(page.getByRole('alert'))
    .toHaveTextContent('datasetCreation.stepOne.uploader.validation.typeError')
  await expect
    .element(trigger)
    .toHaveAccessibleDescription(
      'evaluation.batch.uploadHint datasetCreation.stepOne.uploader.validation.typeError',
    )
  expect(onUploadFile).not.toHaveBeenCalled()
})
