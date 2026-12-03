import type { Props } from '../csv-uploader'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import * as React from 'react'
import CSVUploader from '../csv-uploader'

describe('CSVUploader', () => {
  const updateFile = vi.fn()

  const renderComponent = (props?: Partial<Props>) => {
    const mergedProps: Props = {
      file: undefined,
      updateFile,
      ...props,
    }
    return render(<CSVUploader {...mergedProps} />)
  }

  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('should open the file picker when clicking browse', async () => {
    const user = userEvent.setup()
    const clickSpy = vi.spyOn(HTMLInputElement.prototype, 'click')
    renderComponent()

    await user.click(screen.getByRole('button', { name: 'appAnnotation.batchModal.browse' }))

    expect(clickSpy).toHaveBeenCalledTimes(1)
    clickSpy.mockRestore()
  })

  it('should upload the dropped file', async () => {
    const file = new File(['content'], 'input.csv', { type: 'text/csv' })
    renderComponent()

    fireEvent.drop(screen.getByText('appAnnotation.batchModal.csvUploadTitle'), {
      dataTransfer: { types: ['Files'], files: [file] },
    })

    await waitFor(() => expect(updateFile).toHaveBeenCalledWith(file))
  })

  it('should show an error when multiple files are dropped', async () => {
    const fileA = new File(['a'], 'a.csv', { type: 'text/csv' })
    const fileB = new File(['b'], 'b.csv', { type: 'text/csv' })
    renderComponent()

    fireEvent.drop(screen.getByText('appAnnotation.batchModal.csvUploadTitle'), {
      dataTransfer: { types: ['Files'], files: [fileA, fileB] },
    })

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'datasetCreation.stepOne.uploader.validation.count',
    )
    expect(
      screen.getByRole('button', { name: 'appAnnotation.batchModal.browse' }),
    ).toHaveAccessibleDescription('datasetCreation.stepOne.uploader.validation.count')
    expect(updateFile).not.toHaveBeenCalled()
  })

  it('should show a type error and keep the file when a non-CSV file is dropped', async () => {
    const file = new File(['content'], 'notes.txt', { type: 'text/plain' })
    renderComponent()

    fireEvent.drop(screen.getByText('appAnnotation.batchModal.csvUploadTitle'), {
      dataTransfer: { types: ['Files'], files: [file] },
    })

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'datasetCreation.stepOne.uploader.validation.typeError',
    )
    expect(updateFile).not.toHaveBeenCalled()
  })

  it('clears the error once a valid file is selected', async () => {
    const user = userEvent.setup()
    const { container } = renderComponent()

    fireEvent.drop(screen.getByText('appAnnotation.batchModal.csvUploadTitle'), {
      dataTransfer: {
        types: ['Files'],
        files: [new File(['x'], 'notes.txt', { type: 'text/plain' })],
      },
    })
    expect(await screen.findByRole('alert')).toBeInTheDocument()

    const file = new File(['data'], 'report.csv', { type: 'text/csv' })
    await user.upload(container.querySelector<HTMLInputElement>('input[type="file"]')!, file)

    expect(updateFile).toHaveBeenCalledWith(file)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('allows selecting the same file again after removing it', async () => {
    const user = userEvent.setup()
    const file = new File(['data'], 'report.csv', { type: 'text/csv' })
    function ControlledUploader() {
      const [selected, setSelected] = React.useState<File>()
      return (
        <CSVUploader
          file={selected}
          updateFile={(next) => {
            updateFile(next)
            setSelected(next)
          }}
        />
      )
    }
    const { container } = render(<ControlledUploader />)
    const input = container.querySelector<HTMLInputElement>('input[type="file"]')!
    await user.upload(input, file)
    expect(screen.getByText('report')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /operation\.delete$/ }))
    expect(screen.queryByText('report')).not.toBeInTheDocument()
    expect(updateFile).toHaveBeenLastCalledWith(undefined)
    await user.upload(input, file)
    expect(screen.getByText('report')).toBeInTheDocument()
    expect(updateFile).toHaveBeenCalledTimes(3)
    expect(updateFile).toHaveBeenLastCalledWith(file)
  })
})
