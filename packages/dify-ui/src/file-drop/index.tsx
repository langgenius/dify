'use client'

import type { BaseUIComponentProps, NativeButtonProps } from '@base-ui/react/internals/types'
import { useButton } from '@base-ui/react/internals/use-button'
import { useRenderElement } from '@base-ui/react/internals/useRenderElement'
import { ownerWindow } from '@base-ui/utils/owner'
import { contains } from '@base-ui/utils/shadowDom'
import * as React from 'react'
import { cn } from '../cn'
import { focusRingClassName } from '../internal/focus'
import { resolveClassName } from '../internal/resolve-class-name'
import { expandDataTransferItems, extractDroppedFiles, matchesAccept } from './utils'

type FileDropEventReason = 'drop' | 'input-change'

type FileDropEventDetails =
  | {
      /**
       * What delivered the files: a drop, or a change of the native file picker.
       */
      reason: 'drop'
      /**
       * The native event that delivered the files.
       */
      event: DragEvent
    }
  | { reason: 'input-change'; event: Event }

type FileDropRejectionReason = 'type' | 'count'

type FileDropRejection = {
  /**
   * The rejected file.
   */
  file: File
  /**
   * Why the file was rejected.
   * - `'type'`: the file does not match `accept`.
   * - `'count'`: the selection exceeds the allowed number of files.
   */
  reason: FileDropRejectionReason
}

type FileDropState = {
  dragging: boolean
  disabled: boolean
}

type FileDropSharedProps = Omit<BaseUIComponentProps<'div', FileDropState>, 'onDrop'> & {
  /** Configures the native file picker and, unless `validate={false}`, filters selected files using `<input accept>` syntax. */
  accept?: string
  /**
   * Whether the component should ignore drops and file picker activation.
   * @default false
   */
  disabled?: boolean
  /** Replaces each dropped folder with the files inside it, recursively. */
  expandDirectories?: boolean
}

type FileDropSingleProps = {
  /**
   * Whether more than one file can be selected.
   * @default false
   */
  multiple?: false
  maxFiles?: never
  /**
   * Whether selected files are filtered by `accept` and file count.
   * When `false`, every dropped or picked file goes to `onFilesSelect`; `accept` and `multiple`
   * still configure the native file picker.
   * @default true
   */
  validate?: true
  /** Receives exactly one file. Any multi-file selection is rejected as a whole with `count`. */
  onFileSelect: (file: File, eventDetails: FileDropEventDetails) => void
  onFilesSelect?: never
  /**
   * Receives the files rejected by `accept` or the file count.
   */
  onFilesReject?: (rejections: FileDropRejection[], eventDetails: FileDropEventDetails) => void
}

type FileDropMultipleProps = {
  multiple: boolean
  /** Type-accepted files past this limit are rejected with `count`, keeping the first ones. */
  maxFiles?: number
  validate?: true
  onFileSelect?: never
  /**
   * Receives the accepted files.
   */
  onFilesSelect: (files: File[], eventDetails: FileDropEventDetails) => void
  onFilesReject?: (rejections: FileDropRejection[], eventDetails: FileDropEventDetails) => void
}

type FileDropUnvalidatedProps = {
  multiple?: boolean
  maxFiles?: never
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

const FileDropContext = React.createContext<FileDropContextValue | null>(null)

function useFileDropContext() {
  const context = React.use(FileDropContext)
  if (!context) throw new Error('FileDropTrigger must be placed within FileDrop.')
  return context
}

function isNode(value: unknown, root: Element): value is Node {
  const NodeCtor = ownerWindow(root).Node ?? Node
  return value instanceof NodeCtor
}

function containsNode(parent: Element, child: Node) {
  if (parent.contains(child)) return true
  const ElementCtor = ownerWindow(parent).Element ?? Element
  const element = child instanceof ElementCtor ? child : child.parentElement
  return element !== null && contains(parent, element)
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
    containsNode(event.currentTarget, event.target)
  )
}

/**
 * Receives local files via drag-and-drop or the system file picker, letting non-file drags pass
 * through untouched.
 * Renders a `<div>` element.
 *
 * Exposes `data-dragging` and `data-disabled` without imposing surface styles; validates `accept`
 * and file counts unless `validate={false}`.
 */
function FileDrop({
  render,
  className,
  style,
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
  const [dragging, setDragging] = React.useState(false)
  const dragTargetsRef = React.useRef<Set<Node>>(null)
  const inputRef = React.useRef<HTMLInputElement>(null)
  const dropEpochRef = React.useRef(0)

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

  const latestRef = React.useRef({ disabled, selectFiles })
  React.useEffect(() => {
    latestRef.current = { disabled, selectFiles }
  })
  React.useEffect(() => {
    if (!disabled) return
    dragTargetsRef.current?.clear()
    dropEpochRef.current += 1
  }, [disabled])
  React.useEffect(
    () => () => {
      dropEpochRef.current += 1
    },
    [],
  )

  const openPicker = React.useCallback(() => inputRef.current?.click(), [])
  const state: FileDropState = { dragging: dragging && !disabled, disabled }
  const context = React.useMemo(
    () => ({ dragging: state.dragging, disabled, openPicker }),
    [state.dragging, disabled, openPicker],
  )

  const element = useRenderElement(
    'div',
    { render, className, style },
    {
      state,
      props: [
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
            if (isNode(event.relatedTarget, root) && !containsNode(root, event.relatedTarget)) {
              targets.clear()
              setDragging(false)
              return
            }
            targets.delete(event.target)
            for (const target of targets) {
              if (!containsNode(root, target)) targets.delete(target)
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
            selectFiles(extractDroppedFiles(event.dataTransfer), source)
          },
          children: (
            <React.Fragment>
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
            </React.Fragment>
          ),
        },
        elementProps,
      ],
    },
  )

  return <FileDropContext value={context}>{element}</FileDropContext>
}

type FileDropTriggerProps = NativeButtonProps & BaseUIComponentProps<'button', FileDropState>

/**
 * Opens the system file picker as the keyboard and screen-reader path to the drop area.
 * Renders a `<button>` element.
 */
function FileDropTrigger({
  render,
  className,
  style,
  disabled: disabledProp,
  nativeButton = true,
  ...elementProps
}: FileDropTriggerProps) {
  const context = useFileDropContext()
  const disabled = context.disabled || !!disabledProp
  const state: FileDropState = { dragging: context.dragging, disabled }
  const { getButtonProps, buttonRef } = useButton({
    disabled,
    native: nativeButton,
  })

  return useRenderElement(
    'button',
    {
      render,
      style,
      className: (currentState: FileDropState) =>
        cn(
          focusRingClassName,
          'data-disabled:cursor-not-allowed',
          resolveClassName(className, currentState),
        ),
    },
    {
      state,
      ref: buttonRef,
      props: [
        {
          onClick: disabled ? undefined : context.openPicker,
        },
        elementProps,
        getButtonProps,
      ],
    },
  )
}

export { FileDrop, FileDropTrigger }
export type {
  FileDropEventDetails,
  FileDropEventReason,
  FileDropProps,
  FileDropRejection,
  FileDropRejectionReason,
  FileDropTriggerProps,
}
