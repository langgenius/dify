'use client'

import { mergeProps } from '@langgenius/dify-ui/merge-props'
import { useRender } from '@langgenius/dify-ui/use-render'
import { createContext, use, useCallback, useEffect, useMemo, useRef, useState } from 'react'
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
  /** Configures the native file picker and, unless `validate={false}`, filters selected files using `<input accept>` syntax. */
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
  /** Type-accepted files past this limit are rejected with `count`, keeping the first ones. */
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

function isNode(value: unknown, root: Element): value is Node {
  const NodeCtor = root.ownerDocument.defaultView?.Node ?? Node
  return value instanceof NodeCtor
}

function isOwnFileDrag<
  E extends {
    currentTarget: Element
    target: EventTarget
    dataTransfer: DataTransfer | null
  },
>(event: E): event is E & { target: Node; dataTransfer: DataTransfer } {
  return (
    (event.dataTransfer?.types.includes('Files') ?? false) &&
    isNode(event.target, event.currentTarget) &&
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
  const dragTargetsRef = useRef<Set<Node>>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const dropEpochRef = useRef(0)

  if (disabled && dragging) setDragging(false)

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
    if (maxFiles !== undefined) {
      const limit = Number.isNaN(maxFiles) ? 0 : Math.max(0, maxFiles)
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

  const latestRef = useRef({ disabled, selectFiles })
  useEffect(() => {
    latestRef.current = { disabled, selectFiles }
  })
  useEffect(() => {
    if (!disabled) return
    dragTargetsRef.current?.clear()
    dropEpochRef.current += 1
  }, [disabled])
  useEffect(
    () => () => {
      dropEpochRef.current += 1
    },
    [],
  )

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
          const targets = (dragTargetsRef.current ??= new Set())
          targets.add(event.target)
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
          const targets = dragTargetsRef.current
          if (!targets) return
          if (isNode(event.relatedTarget, root) && !root.contains(event.relatedTarget)) {
            targets.clear()
            setDragging(false)
            return
          }
          targets.delete(event.target)
          for (const target of targets) {
            if (!root.contains(target)) targets.delete(target)
          }
          if (!targets.size) setDragging(false)
        },
        onDrop(event) {
          if (!isOwnFileDrag(event)) return
          event.preventDefault()
          event.stopPropagation()
          dragTargetsRef.current?.clear()
          setDragging(false)
          if (disabled) return
          const source = { reason: 'drop', event: event.nativeEvent } as const
          if (expandDirectories && event.dataTransfer.items) {
            const epoch = dropEpochRef.current
            void expandDataTransferItems(event.dataTransfer.items).then((files) => {
              if (dropEpochRef.current !== epoch || latestRef.current.disabled) return
              latestRef.current.selectFiles(files, source)
            })
            return
          }
          selectFiles(Array.from(event.dataTransfer.files), source)
        },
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
                event.stopPropagation()
                const files = Array.from(event.currentTarget.files ?? [])
                event.currentTarget.value = ''
                if (disabled) return
                selectFiles(files, { reason: 'input-change', event: event.nativeEvent })
              }}
            />
          </>
        ),
      },
      elementProps,
    ),
  })

  return <FileDropContext value={context}>{element}</FileDropContext>
}

type FileDropTriggerProps = useRender.ComponentProps<'button', FileDropState>

/** Opens the system file picker. It is the keyboard and screen reader path to the drop area. */
function FileDropTrigger({
  render,
  disabled: disabledProp,
  ...elementProps
}: FileDropTriggerProps) {
  const context = useFileDropContext()
  const disabled = context.disabled || !!disabledProp
  return useRender({
    render,
    defaultTagName: 'button',
    state: { dragging: context.dragging, disabled },
    props: mergeProps<'button'>(
      { type: 'button', disabled, onClick: disabled ? undefined : context.openPicker },
      elementProps,
    ),
  })
}

export { FileDrop, FileDropTrigger }
export type { FileDropEventDetails, FileDropProps, FileDropRejection, FileDropTriggerProps }
