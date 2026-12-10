import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { toast } from '@/app/notifications'
import { Uploader } from '../uploader'

vi.mock('@/app/notifications', () => ({
  toast: {
    error: vi.fn(),
  },
}))

describe('Uploader', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  const getDropZone = (container: HTMLElement) => container.firstChild as HTMLElement

  const getHiddenInput = () => document.querySelector<HTMLInputElement>('input[type="file"]')!

  function ControlledUploader({ initialFile }: { initialFile?: File }) {
    const [file, setFile] = useState<File | undefined>(initialFile)

    return <Uploader file={file} updateFile={setFile} />
  }

  it('should upload a single dropped file', () => {
    const updateFile = vi.fn()
    const file = new File(['name: demo'], 'demo.yml', { type: 'text/yaml' })

    const { container } = render(<Uploader file={undefined} updateFile={updateFile} />)

    const dropZone = getDropZone(container)
    fireEvent.drop(dropZone, {
      dataTransfer: {
        types: ['Files'],
        files: [file],
      },
    })

    expect(updateFile).toHaveBeenCalledWith(file)
  })

  it('rejects an unsupported file from picker and preserves the current state', async () => {
    const user = userEvent.setup({ applyAccept: false })
    render(<ControlledUploader initialFile={undefined} />)
    const invalid = new File(['binary'], 'wrong.zip')
    await user.upload(getHiddenInput(), invalid)
    expect(screen.getByRole('button', { name: 'app.dslUploader.browse' })).toBeInTheDocument()
    expect(screen.queryByText('wrong.zip')).not.toBeInTheDocument()
    expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('dslUploader.invalidFileType'))
  })

  it('rejects an unsupported file from drop and preserves the current state', () => {
    const file = new File(['app: demo'], 'demo.yml')
    const { container } = render(<ControlledUploader initialFile={file} />)
    const invalid = new File(['binary'], 'wrong.zip')
    fireEvent.drop(getDropZone(container), {
      dataTransfer: { types: ['Files'], files: [invalid] },
    })
    expect(screen.getByRole('group', { name: 'demo.yml' })).toBeInTheDocument()
    expect(screen.queryByText('wrong.zip')).not.toBeInTheDocument()
    expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('dslUploader.invalidFileType'))
  })

  it('honors the pipeline extension instead of treating every upload as an App package', () => {
    const updateFile = vi.fn()
    const { container } = render(
      <Uploader file={undefined} updateFile={updateFile} importType="pipeline" />,
    )
    fireEvent.drop(getDropZone(container), {
      dataTransfer: { types: ['Files'], files: [new File(['PK'], 'agent.ifpkg')] },
    })
    expect(updateFile).not.toHaveBeenCalled()
    const pipeline = new File(['pipeline'], 'knowledge.PIPELINE')
    fireEvent.drop(getDropZone(container), {
      dataTransfer: { types: ['Files'], files: [pipeline] },
    })
    expect(updateFile).toHaveBeenCalledWith(pipeline)
  })

  it('updates App file metadata when replacing a package with DSL', () => {
    const updateFile = vi.fn()
    const { rerender } = render(
      <Uploader importType="app" file={new File(['PK'], 'agent.IFPKG')} updateFile={updateFile} />,
    )
    expect(screen.getByText('app.appPackage')).toBeInTheDocument()

    rerender(
      <Uploader
        importType="app"
        file={new File(['app: demo'], 'app.yml')}
        updateFile={updateFile}
      />,
    )
    expect(screen.getByText('DSL')).toBeInTheDocument()
    expect(screen.queryByText('app.appPackage')).not.toBeInTheDocument()
  })

  it('should reject dropping multiple files', () => {
    const updateFile = vi.fn()
    const fileA = new File(['a'], 'a.yml', { type: 'text/yaml' })
    const fileB = new File(['b'], 'b.yml', { type: 'text/yaml' })

    const { container } = render(<Uploader file={undefined} updateFile={updateFile} />)

    const dropZone = getDropZone(container)
    fireEvent.drop(dropZone, {
      dataTransfer: {
        types: ['Files'],
        files: [fileA, fileB],
      },
    })

    expect(toast.error).toHaveBeenCalledWith(
      expect.stringMatching(/(?:^|\.)stepOne\.uploader\.validation\.count(?=$|:)/),
    )
    expect(updateFile).not.toHaveBeenCalled()
  })

  it('should move keyboard focus to the selected file row before the remove action', async () => {
    const user = userEvent.setup()
    const nextFile = new File(['next'], 'next.yml', { type: 'text/yaml' })
    render(<ControlledUploader />)

    const browseButton = screen.getByRole('button', {
      name: /(?:^|\.)dslUploader\.browse(?=$|:)/,
    })
    browseButton.focus()
    await user.keyboard('{Enter}')
    fireEvent.change(getHiddenInput(), {
      target: {
        files: [nextFile],
      },
    })

    const fileRow = screen.getByRole('group', { name: 'next.yml' })
    const deleteButton = screen.getByRole('button', {
      name: /(?:^|\.)operation\.delete(?=$|:)/,
    })

    expect(fileRow).toHaveFocus()
    await user.tab()
    expect(deleteButton).toHaveFocus()
  })

  it('should preserve focus ownership after selecting a file with a pointer', async () => {
    const user = userEvent.setup()
    const nextFile = new File(['next'], 'next.yml', { type: 'text/yaml' })
    render(<ControlledUploader />)

    await user.click(screen.getByRole('button', { name: /(?:^|\.)dslUploader\.browse(?=$|:)/ }))
    fireEvent.change(getHiddenInput(), {
      target: {
        files: [nextFile],
      },
    })

    expect(screen.getByRole('group', { name: 'next.yml' })).toHaveFocus()
  })

  it('should not move focus when a file is dropped', () => {
    const nextFile = new File(['next'], 'next.yml', { type: 'text/yaml' })
    const { container } = render(
      <>
        <button type="button">Outside</button>
        <ControlledUploader />
      </>,
    )
    const outsideButton = screen.getByRole('button', { name: 'Outside' })
    outsideButton.focus()

    fireEvent.drop(container.children[1]!, {
      dataTransfer: {
        types: ['Files'],
        files: [nextFile],
      },
    })

    expect(outsideButton).toHaveFocus()
  })

  it('should restore keyboard focus to Browse after removing the file', async () => {
    const user = userEvent.setup()
    const file = new File(['name: demo'], 'demo.yml', { type: 'text/yaml' })
    render(<ControlledUploader initialFile={file} />)

    const deleteButton = screen.getByRole('button', {
      name: /(?:^|\.)operation\.delete(?=$|:)/,
    })
    deleteButton.focus()
    await user.keyboard('{Enter}')

    expect(screen.getByRole('button', { name: /(?:^|\.)dslUploader\.browse(?=$|:)/ })).toHaveFocus()
  })

  it('allows choosing the same file after removing it', async () => {
    const user = userEvent.setup()
    const file = new File(['app: demo'], 'demo.yml', { type: 'text/yaml' })
    render(<ControlledUploader />)
    await user.upload(getHiddenInput(), file)
    expect(screen.getByRole('group', { name: 'demo.yml' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /operation\.delete$/ }))
    expect(screen.queryByRole('group', { name: 'demo.yml' })).not.toBeInTheDocument()
    await user.upload(getHiddenInput(), file)
    expect(screen.getByRole('group', { name: 'demo.yml' })).toBeInTheDocument()
  })
})
