'use client'

import { mergeProps } from '@langgenius/dify-ui/merge-props'
import { useRender } from '@langgenius/dify-ui/use-render'
import { createContext, use, useRef, useState } from 'react'
import { expandDataTransferItems, matchesAccept } from './utils'

type FileDropEventDetails =
  | { reason: 'drop'; event: DragEvent }
  | { reason: 'input-change'; event: Event }

type FileDropRejection = {
  file: File
  reason: 'type' | 'count'
}

type FileDropState = {
  dragging: boolean
  disabled: boolean
}

type FileDropSharedProps = Omit<useRender.ComponentProps<'div', FileDropState>, 'onDrop'> & {
  /** One rule for the file picker and for dropped files, in the `<input accept>` format. */
  accept?: string
  disabled?: boolean
  onFilesReject?: (rejections: FileDropRejection[], eventDetails: FileDropEventDetails) => void
}

type FileDropSingleProps = {
  multiple?: false
  maxFiles?: never
  expandDirectories?: never
  onFileSelect: (file: File, eventDetails: FileDropEventDetails) => void
  onFilesSelect?: never
}

type FileDropMultipleProps = {
  multiple?: boolean
  maxFiles?: number
  /** Replaces each dropped folder with the files inside it, recursively. */
  expandDirectories?: boolean
  onFileSelect?: never
  onFilesSelect: (files: File[], eventDetails: FileDropEventDetails) => void
}

type FileDropProps = FileDropSharedProps & (FileDropSingleProps | FileDropMultipleProps)

type FileDropContextValue = {
  disabled: boolean
  openPicker: () => void
}

const FileDropContext = createContext<FileDropContextValue | null>(null)

function useFileDropContext() {
  const context = use(FileDropContext)
  if (!context) throw new Error('FileDropTrigger must be placed within FileDrop.')
  return context
}

function isOwnFileDrag(event: {
  currentTarget: Element
  target: EventTarget
  dataTransfer: DataTransfer
}) {
  return (
    event.dataTransfer.types.includes('Files') &&
    event.target instanceof Node &&
    event.currentTarget.contains(event.target)
  )
}

/**
 * Receives files dropped on it or chosen from the system file picker.
 * Drags that carry no files, such as selected text, pass through untouched.
 */
function FileDrop({
  render,
  accept,
  disabled = false,
  multiple,
  maxFiles,
  expandDirectories,
  onFileSelect,
  onFilesSelect,
  onFilesReject,
  children,
  ...elementProps
}: FileDropProps) {
  const [dragging, setDragging] = useState(false)
  const dragTargetsRef = useRef<EventTarget[]>([])
  const inputRef = useRef<HTMLInputElement>(null)

  const selectFiles = (files: File[], eventDetails: FileDropEventDetails) => {
    if (!files.length) return
    const rejections: FileDropRejection[] = []
    let accepted = files.filter((file) => {
      if (matchesAccept(file, accept)) return true
      rejections.push({ file, reason: 'type' })
      return false
    })
    const limit = multiple ? maxFiles : 1
    if (limit !== undefined && accepted.length > limit) {
      const overflow = multiple ? accepted.slice(limit) : accepted
      rejections.push(...overflow.map((file) => ({ file, reason: 'count' as const })))
      accepted = multiple ? accepted.slice(0, limit) : []
    }
    if (rejections.length) onFilesReject?.(rejections, eventDetails)
    if (!accepted.length) return
    if (onFilesSelect) onFilesSelect(accepted, eventDetails)
    else onFileSelect(accepted[0]!, eventDetails)
  }

  const context: FileDropContextValue = {
    disabled,
    openPicker: () => inputRef.current?.click(),
  }

  const element = useRender({
    render,
    defaultTagName: 'div',
    state: { dragging: dragging && !disabled, disabled },
    props: mergeProps<'div'>(
      {
        onDragEnter(event) {
          if (!isOwnFileDrag(event)) return
          event.preventDefault()
          event.stopPropagation()
          if (disabled) return
          if (!dragTargetsRef.current.includes(event.target))
            dragTargetsRef.current = [...dragTargetsRef.current, event.target]
          setDragging(true)
        },
        onDragOver(event) {
          if (!isOwnFileDrag(event)) return
          event.preventDefault()
          event.stopPropagation()
          event.dataTransfer.dropEffect = disabled ? 'none' : 'copy'
        },
        onDragLeave(event) {
          if (!isOwnFileDrag(event)) return
          event.preventDefault()
          event.stopPropagation()
          const root = event.currentTarget
          dragTargetsRef.current = dragTargetsRef.current.filter(
            (target) => target !== event.target && target instanceof Node && root.contains(target),
          )
          if (!dragTargetsRef.current.length) setDragging(false)
        },
        onDrop(event) {
          if (!isOwnFileDrag(event)) return
          event.preventDefault()
          event.stopPropagation()
          dragTargetsRef.current = []
          setDragging(false)
          if (disabled) return
          const eventDetails = { reason: 'drop', event: event.nativeEvent } as const
          if (multiple && expandDirectories) {
            void expandDataTransferItems(event.dataTransfer.items).then((files) =>
              selectFiles(files, eventDetails),
            )
            return
          }
          selectFiles(Array.from(event.dataTransfer.files), eventDetails)
        },
      },
      elementProps,
      {
        children: (
          <>
            {children}
            <input
              ref={inputRef}
              type="file"
              hidden
              accept={accept}
              multiple={multiple}
              disabled={disabled}
              onClick={(event) => event.stopPropagation()}
              onChange={(event) => {
                const files = Array.from(event.currentTarget.files ?? [])
                event.currentTarget.value = ''
                selectFiles(files, { reason: 'input-change', event: event.nativeEvent })
              }}
            />
          </>
        ),
      },
    ),
  })

  return <FileDropContext value={context}>{element}</FileDropContext>
}

type FileDropTriggerProps = useRender.ComponentProps<'button'>

/** Opens the system file picker. It is the keyboard and screen reader path to the drop area. */
function FileDropTrigger({ render, ...elementProps }: FileDropTriggerProps) {
  const { disabled, openPicker } = useFileDropContext()
  return useRender({
    render,
    defaultTagName: 'button',
    props: mergeProps<'button'>({ type: 'button', disabled, onClick: openPicker }, elementProps),
  })
}

export { FileDrop, FileDropTrigger }
export type { FileDropProps }
