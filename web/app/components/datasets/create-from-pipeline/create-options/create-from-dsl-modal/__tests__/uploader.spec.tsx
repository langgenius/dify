import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import Uploader from '../uploader'

it('selects a pipeline file, displays its name and removes it', async () => {
  const user = userEvent.setup()
  const Harness = () => {
    const [file, setFile] = useState<File>()
    return <Uploader file={file} updateFile={setFile} />
  }
  render(<Harness />)
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
  const file = new File(['pipeline content'], 'documents.pipeline')
  await user.upload(input, file)
  expect(screen.getByText('documents.pipeline')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'app.dslUploader.browse' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.remove' }))
  expect(screen.queryByText('documents.pipeline')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'app.dslUploader.browse' })).toBeInTheDocument()
})

it('shows a rejected drop inline and clears it once a valid file is selected', async () => {
  const user = userEvent.setup()
  const Harness = () => {
    const [file, setFile] = useState<File>()
    return <Uploader file={file} updateFile={setFile} />
  }
  render(<Harness />)
  fireEvent.drop(screen.getByRole('button', { name: 'app.dslUploader.browse' }), {
    dataTransfer: { types: ['Files'], files: [new File(['x'], 'notes.txt')] },
  })
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'datasetCreation.stepOne.uploader.validation.typeError',
  )
  expect(
    screen.getByRole('button', { name: 'app.dslUploader.browse' }),
  ).toHaveAccessibleDescription('datasetCreation.stepOne.uploader.validation.typeError')

  fireEvent.drop(screen.getByRole('button', { name: 'app.dslUploader.browse' }), {
    dataTransfer: {
      types: ['Files'],
      files: [new File(['a'], 'a.pipeline'), new File(['b'], 'b.pipeline')],
    },
  })
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'datasetCreation.stepOne.uploader.validation.count',
  )

  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
  await user.upload(input, new File(['pipeline content'], 'documents.pipeline'))
  expect(screen.getByText('documents.pipeline')).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})
