import type {
  FileDropEventDetails,
  FileDropEventReason,
  FileDropProps,
  FileDropRejection,
  FileDropRejectionReason,
  FileDropTriggerProps,
} from '@langgenius/dify-ui/file-drop'
import type * as React from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import { expectTypeOf } from 'vite-plus/test'

type ExpectedFileDropState = {
  dragging: boolean
  disabled: boolean
}

export function fileDropTypeContracts(
  divRef: React.Ref<HTMLDivElement>,
  buttonRef: React.Ref<HTMLButtonElement>,
  dynamicMultiple: boolean,
) {
  expectTypeOf<FileDropEventReason>().toEqualTypeOf<'drop' | 'input-change'>()
  expectTypeOf<FileDropRejectionReason>().toEqualTypeOf<'type' | 'count'>()
  expectTypeOf<FileDropRejection>().toEqualTypeOf<{
    file: File
    reason: FileDropRejectionReason
  }>()
  expectTypeOf<FileDropEventDetails>().toEqualTypeOf<
    { reason: 'drop'; event: DragEvent } | { reason: 'input-change'; event: Event }
  >()

  const checkPartProps = (root: FileDropProps, trigger: FileDropTriggerProps) => ({
    root,
    trigger,
  })

  const single = (
    <FileDrop
      ref={divRef}
      accept=".csv"
      className={(state) => {
        expectTypeOf(state).toEqualTypeOf<ExpectedFileDropState>()
        return state.dragging ? 'border-components-dropzone-border-accent' : undefined
      }}
      style={(state) => {
        expectTypeOf(state).toEqualTypeOf<ExpectedFileDropState>()
        return { opacity: state.disabled ? 0.5 : 1 }
      }}
      onDragEnter={(event) => {
        event.preventBaseUIHandler()
      }}
      onFileSelect={(file, eventDetails) => {
        expectTypeOf(file).toEqualTypeOf<File>()
        expectTypeOf(eventDetails).toEqualTypeOf<FileDropEventDetails>()
        if (eventDetails.reason === 'drop')
          expectTypeOf(eventDetails.event).toEqualTypeOf<DragEvent>()
        else expectTypeOf(eventDetails.event).toEqualTypeOf<Event>()
      }}
      onFilesReject={(rejections, eventDetails) => {
        expectTypeOf(rejections).toEqualTypeOf<FileDropRejection[]>()
        expectTypeOf(eventDetails).toEqualTypeOf<FileDropEventDetails>()
      }}
      render={(props, state) => {
        expectTypeOf(state).toEqualTypeOf<ExpectedFileDropState>()
        return <section {...props} />
      }}
    >
      <FileDropTrigger
        ref={buttonRef}
        className={(state) => {
          expectTypeOf(state).toEqualTypeOf<ExpectedFileDropState>()
          return state.dragging ? 'underline' : undefined
        }}
        style={(state) => ({ opacity: state.disabled ? 0.5 : 1 })}
        onClick={(event) => {
          event.preventBaseUIHandler()
        }}
        render={<Button variant="secondary" />}
      >
        Browse
      </FileDropTrigger>
      <FileDropTrigger
        nativeButton={false}
        render={(props, state) => {
          expectTypeOf(state).toEqualTypeOf<ExpectedFileDropState>()
          return <span {...props} />
        }}
      >
        Non-native trigger
      </FileDropTrigger>
    </FileDrop>
  )

  const multiple = (
    <FileDrop
      multiple={dynamicMultiple}
      maxFiles={5}
      expandDirectories
      onFilesSelect={(files, eventDetails) => {
        expectTypeOf(files).toEqualTypeOf<File[]>()
        expectTypeOf(eventDetails).toEqualTypeOf<FileDropEventDetails>()
      }}
      onFilesReject={(rejections) => {
        expectTypeOf(rejections).toEqualTypeOf<FileDropRejection[]>()
      }}
    >
      <FileDropTrigger>Browse</FileDropTrigger>
    </FileDrop>
  )

  const unvalidated = (
    <FileDrop
      accept=".yaml,.yml"
      validate={false}
      onFilesSelect={(files, eventDetails) => {
        expectTypeOf(files).toEqualTypeOf<File[]>()
        expectTypeOf(eventDetails).toEqualTypeOf<FileDropEventDetails>()
      }}
    >
      <FileDropTrigger>Browse</FileDropTrigger>
    </FileDrop>
  )

  // @ts-expect-error Single-file callback cannot be combined with multiple={true}.
  const multipleWithSingleCallback = <FileDrop multiple onFileSelect={() => {}} />
  // @ts-expect-error maxFiles requires multiple selection with onFilesSelect.
  const singleWithMaxFiles = <FileDrop maxFiles={2} onFileSelect={() => {}} />
  // @ts-expect-error onFilesSelect requires either multiple or validate={false}.
  const filesSelectWithoutMultiple = <FileDrop onFilesSelect={() => {}} />
  const unvalidatedWithReject = (
    // @ts-expect-error validate={false} does not emit rejections.
    <FileDrop validate={false} onFilesSelect={() => {}} onFilesReject={() => {}} />
  )
  const unvalidatedWithMaxFiles = (
    // @ts-expect-error validate={false} does not accept maxFiles.
    <FileDrop validate={false} maxFiles={3} onFilesSelect={() => {}} />
  )
  // @ts-expect-error FileDrop owns onDrop and exposes onFileSelect / onFilesSelect instead.
  const nativeOnDrop = <FileDrop onFileSelect={() => {}} onDrop={() => {}} />

  return {
    checkPartProps,
    filesSelectWithoutMultiple,
    multiple,
    multipleWithSingleCallback,
    nativeOnDrop,
    single,
    singleWithMaxFiles,
    unvalidated,
    unvalidatedWithMaxFiles,
    unvalidatedWithReject,
  }
}
