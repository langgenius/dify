'use client'

import { mergeProps } from '@langgenius/dify-ui/merge-props'
import { useRender } from '@langgenius/dify-ui/use-render'
import { createContext, use, useCallback, useMemo, useRef, useState } from 'react'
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
  /** Replaces each dropped folder with the files inside it, recursively. */
  expandDirectories?: boolean
}

type FileDropSingleProps = {
  multiple?: false
  maxFiles?: never
  validate?: true
  /** Receives exactly one file. Any multi-file selection is rejected as a whole with `count`. */
  onFileSelect: (file: File, eventDetails: FileDropEventDetails) => void
  onFilesSelect?: never
  onFilesReject?: (rejections: FileDropRejection[], eventDetails: FileDropEventDetails) => void
}

type FileDropMultipleProps = {
  multiple: boolean
  /** Applies when `multiple` is set: files past the limit are rejected, the first ones are kept. */
  maxFiles?: number
  validate?: true
  onFileSelect?: never
  onFilesSelect: (files: File[], eventDetails: FileDropEventDetails) => void
  onFilesReject?: (rejections: FileDropRejection[], eventDetails: FileDropEventDetails) => void
}

type FileDropUnvalidatedProps = {
  multiple?: boolean
  maxFiles?: never
  /**
   * Passes every dropped or picked file through `onFilesSelect` without `accept` or count filtering.
   * `accept` and `multiple` still configure the native file picker.
   */
  validate: false
  onFileSelect?: never
  onFilesSelect: (files: File[], eventDetails: FileDropEventDetails) => void
  onFilesReject?: never
}

type FileDropProps = FileDropSharedProps &
  (FileDropSingleProps | FileDropMultipleProps | FileDropUnvalidatedProps)

type FileDropContextValue = FileDropState & {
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
  validate = true,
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
    if (!validate) {
      onFilesSelect?.(files, eventDetails)
      return
    }
    if (!multiple && files.length > 1) {
      onFilesReject?.(
        files.map((file) => ({ file, reason: 'count' as const })),
        eventDetails,
      )
      return
    }
    const rejections: FileDropRejection[] = []
    let accepted = files.filter((file) => {
      if (matchesAccept(file, accept)) return true
      rejections.push({ file, reason: 'type' })
      return false
    })
    if (multiple && maxFiles !== undefined) {
      const limit = Math.max(0, maxFiles)
      if (accepted.length > limit) {
        rejections.push(
          ...accepted.slice(limit).map((file) => ({ file, reason: 'count' as const })),
        )
        accepted = accepted.slice(0, limit)
      }
    }
    if (accepted.length) {
      if (onFilesSelect) onFilesSelect(accepted, eventDetails)
      else onFileSelect(accepted[0]!, eventDetails)
    }
    if (rejections.length) onFilesReject?.(rejections, eventDetails)
  }

  const openPicker = useCallback(() => inputRef.current?.click(), [])
  const state: FileDropState = { dragging: dragging && !disabled, disabled }
  const context = useMemo(
    () => ({ dragging: state.dragging, disabled, openPicker }),
    [state.dragging, disabled, openPicker],
  )

  const element = useRender({
    render,
    defaultTagName: 'div',
    state,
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
          const source = { reason: 'drop', event: event.nativeEvent } as const
          if (expandDirectories) {
            void expandDataTransferItems(event.dataTransfer.items).then((files) =>
              selectFiles(files, source),
            )
            return
          }
          selectFiles(Array.from(event.dataTransfer.files), source)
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

type FileDropTriggerProps = useRender.ComponentProps<'button', FileDropState>

/** Opens the system file picker. It is the keyboard and screen reader path to the drop area. */
function FileDropTrigger({ render, ...elementProps }: FileDropTriggerProps) {
  const context = useFileDropContext()
  const disabled = context.disabled || !!elementProps.disabled
  return useRender({
    render,
    defaultTagName: 'button',
    state: { dragging: context.dragging, disabled },
    props: mergeProps<'button'>({ type: 'button', onClick: context.openPicker }, elementProps, {
      disabled,
    }),
  })
}

export { FileDrop, FileDropTrigger }
export type { FileDropProps, FileDropRejection }
