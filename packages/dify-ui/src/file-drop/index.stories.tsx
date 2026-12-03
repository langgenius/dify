import type { Meta, StoryObj } from '@storybook/react-vite'
import type { FileDropRejection } from '.'
import * as React from 'react'
import { expect } from 'storybook/test'
import { FileDrop, FileDropTrigger } from '.'
import { Button } from '../button'

const meta = {
  title: 'Base/UI/FileDrop',
  component: FileDrop,
  args: {
    onFileSelect: () => {},
  },
  parameters: {
    layout: 'centered',
    docs: {
      description: {
        component:
          'Behavior primitive for receiving local files through drag-and-drop or the system file picker. FileDrop exposes data-dragging and data-disabled without imposing surface styles; FileDropTrigger owns button semantics, focus indicator, and disabled cursor.',
      },
    },
  },
  tags: ['autodocs'],
} satisfies Meta<typeof FileDrop>

export default meta
type Story = StoryObj<typeof meta>

const dropzoneClassName =
  'flex w-96 flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-5 py-6 text-center transition-colors data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent'

function dispatchFileDrop(target: Element, files: File[]) {
  const dataTransfer = new DataTransfer()
  files.forEach((file) => dataTransfer.items.add(file))
  target.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer }))
}

function SingleFileDemo() {
  const [selected, setSelected] = React.useState<File | null>(null)
  const [rejection, setRejection] = React.useState<string | null>(null)

  return (
    <div className="flex flex-col gap-3">
      <FileDrop
        accept=".csv"
        onFileSelect={(file) => {
          setSelected(file)
          setRejection(null)
        }}
        onFilesReject={(rejections) => {
          const reason = rejections[0]?.reason
          setRejection(
            reason === 'count' ? 'Drop a single CSV file.' : 'Only .csv files are supported.',
          )
        }}
        render={<section aria-label="CSV upload area" />}
        className={dropzoneClassName}
      >
        <span aria-hidden className="i-ri-upload-cloud-2-line size-6 text-text-tertiary" />
        <p className="system-sm-regular text-text-secondary">
          Drag and drop a CSV file here, or{' '}
          <FileDropTrigger className="rounded-sm system-sm-medium text-text-accent hover:underline">
            browse
          </FileDropTrigger>
        </p>
        <p className="system-xs-regular text-text-tertiary">Accepts a single .csv file</p>
      </FileDrop>
      {selected && (
        <p className="system-xs-regular text-text-secondary" role="status">
          Selected: {selected.name}
        </p>
      )}
      {rejection && (
        <p className="system-xs-regular text-text-destructive" role="alert">
          {rejection}
        </p>
      )}
    </div>
  )
}

export const SingleFile: Story = {
  render: () => <SingleFileDemo />,
  play: async ({ canvas }) => {
    const area = canvas.getByRole('region', { name: 'CSV upload area' })
    dispatchFileDrop(area, [new File(['a,b'], 'report.csv', { type: 'text/csv' })])
    await expect(await canvas.findByRole('status')).toHaveTextContent('Selected: report.csv')

    dispatchFileDrop(area, [new File(['hello'], 'notes.txt', { type: 'text/plain' })])
    await expect(await canvas.findByRole('alert')).toHaveTextContent(
      'Only .csv files are supported.',
    )
  },
}

function MultipleFilesDemo() {
  const [files, setFiles] = React.useState<File[]>([])
  const [rejections, setRejections] = React.useState<FileDropRejection[]>([])

  return (
    <div className="flex flex-col gap-3">
      <FileDrop
        accept=".md,.txt"
        multiple
        maxFiles={2}
        expandDirectories
        onFilesSelect={(accepted) => {
          setFiles(accepted)
          setRejections([])
        }}
        onFilesReject={(rejected) => {
          setRejections(rejected)
        }}
        render={<section aria-label="Document upload area" />}
        className={dropzoneClassName}
      >
        <span aria-hidden className="i-ri-folder-upload-line size-6 text-text-tertiary" />
        <p className="system-sm-regular text-text-secondary">
          Drop up to 2 Markdown or text files, or{' '}
          <FileDropTrigger className="rounded-sm system-sm-medium text-text-accent hover:underline">
            choose files
          </FileDropTrigger>
        </p>
        <p className="system-xs-regular text-text-tertiary">Folders are expanded recursively</p>
      </FileDrop>
      {files.length > 0 && (
        <p className="system-xs-regular text-text-secondary" role="status">
          Accepted: {files.map((file) => file.name).join(', ')}
        </p>
      )}
      {rejections.length > 0 && (
        <p className="system-xs-regular text-text-destructive" role="alert">
          Rejected: {rejections.map((item) => `${item.file.name} (${item.reason})`).join(', ')}
        </p>
      )}
    </div>
  )
}

export const MultipleWithLimit: Story = {
  render: () => <MultipleFilesDemo />,
  play: async ({ canvas }) => {
    const area = canvas.getByRole('region', { name: 'Document upload area' })
    dispatchFileDrop(area, [
      new File(['# A'], 'a.md', { type: 'text/markdown' }),
      new File(['# B'], 'b.md', { type: 'text/markdown' }),
      new File(['# C'], 'c.md', { type: 'text/markdown' }),
    ])
    await expect(await canvas.findByRole('status')).toHaveTextContent('Accepted: a.md, b.md')
    await expect(await canvas.findByRole('alert')).toHaveTextContent('Rejected: c.md (count)')
  },
}

export const ButtonTrigger: Story = {
  render: () => (
    <FileDrop
      accept="image/*"
      onFileSelect={() => {}}
      render={<section aria-label="Image upload area" />}
      className={dropzoneClassName}
    >
      <p className="system-sm-regular text-text-secondary">Drop an image here to preview</p>
      <FileDropTrigger render={<Button variant="secondary" size="small" />}>
        Upload image
      </FileDropTrigger>
    </FileDrop>
  ),
}

export const Disabled: Story = {
  render: () => (
    <FileDrop
      accept=".csv"
      disabled
      onFileSelect={() => {}}
      render={<section aria-label="Disabled upload area" />}
      className={dropzoneClassName}
    >
      <p className="system-sm-regular text-text-secondary">
        Uploads are unavailable right now.{' '}
        <FileDropTrigger className="rounded-sm system-sm-medium text-text-accent">
          Browse
        </FileDropTrigger>
      </p>
    </FileDrop>
  ),
  play: async ({ canvas }) => {
    await expect(canvas.getByRole('button', { name: 'Browse' })).toBeDisabled()
  },
}
