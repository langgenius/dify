import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { VarInInspect } from '@/types/workflow'
import { cn } from '@langgenius/dify-ui/cn'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useEffect, useMemo, useRef, useState } from 'react'
import { getProcessedFiles } from '@/app/components/base/file-uploader/utils'
import { useStore } from '@/app/components/workflow/store/workflow'
import BoolValue from '../panel/chat-variable-panel/components/bool-value'
import {
  BoolArraySection,
  ErrorMessages,
  FileEditorSection,
  JsonEditorSection,
  TextEditorSection,
} from './value-content-sections'
import {
  formatInspectFileValue,
  getValueEditorState,
  isFileValueUploaded,
  validateInspectJsonValue,
} from './value-content.helpers'

type Props = {
  currentVar: VarInInspect
  handleValueChange: (varId: string, value: unknown) => void
  isTruncated: boolean
}

type DraftSource = {
  id: string
  name: string
  type: VarInInspect['type']
  value: unknown
  valueType: VarInInspect['value_type']
}

type DraftState = {
  source: DraftSource
  value: unknown
  json: string
  fileValue: FileEntity[]
  parseError: Error | null
  validationError: string
}

function createDraft(currentVar: VarInInspect): DraftState {
  const { showTextEditor, showJSONEditor, showFileEditor } = getValueEditorState(currentVar)
  let value: unknown
  if (showTextEditor) {
    if (currentVar.value_type === 'number') value = JSON.stringify(currentVar.value)
    else if (!currentVar.value) value = ''
    else value = currentVar.value
  }

  return {
    source: {
      id: currentVar.id,
      name: currentVar.name,
      type: currentVar.type,
      value: currentVar.value,
      valueType: currentVar.value_type,
    },
    value,
    json: showJSONEditor
      ? currentVar.value != null
        ? JSON.stringify(currentVar.value, null, 2)
        : ''
      : '',
    fileValue: showFileEditor ? formatInspectFileValue(currentVar) : [],
    parseError: null,
    validationError: '',
  }
}

function isSameDraftSource(source: DraftSource, currentVar: VarInInspect) {
  return (
    source.id === currentVar.id &&
    source.name === currentVar.name &&
    source.type === currentVar.type &&
    source.valueType === currentVar.value_type &&
    Object.is(source.value, currentVar.value)
  )
}

const ValueContent = ({ currentVar, handleValueChange, isTruncated }: Props) => {
  const contentContainerRef = useRef<HTMLDivElement>(null)
  const errorMessageRef = useRef<HTMLDivElement>(null)
  const [editorHeight, setEditorHeight] = useState(0)
  const {
    showTextEditor,
    showBoolEditor,
    showBoolArrayEditor,
    isSysFiles,
    showJSONEditor,
    showFileEditor,
    textEditorDisabled,
    JSONEditorDisabled,
    hasChunks,
  } = useMemo(() => getValueEditorState(currentVar), [currentVar])
  const fileUploadConfig = useStore((s) => s.fileUploadConfig)

  const [draft, setDraft] = useState<DraftState>(() => createDraft(currentVar))
  let activeDraft = draft
  if (!isSameDraftSource(draft.source, currentVar)) {
    activeDraft = createDraft(currentVar)
    setDraft(activeDraft)
  }
  const { value, json, parseError, validationError, fileValue } = activeDraft

  const updateDraft = (patch: Partial<Omit<DraftState, 'source'>>) => {
    setDraft((prev) => {
      const base = isSameDraftSource(prev.source, currentVar) ? prev : createDraft(currentVar)
      return { ...base, ...patch }
    })
  }

  const valueChangeTimeout = useTimeout()

  const scheduleValueChange = (varId: string, nextValue: unknown) => {
    valueChangeTimeout.start(500, () => {
      handleValueChange(varId, nextValue)
    })
  }

  const handleTextChange = (nextValue: string) => {
    if (isTruncated) return
    if (currentVar.value_type === 'string') updateDraft({ value: nextValue })

    if (currentVar.value_type === 'number') {
      updateDraft({ value: nextValue })
      if (!/^-?\d+(?:\.\d*)?$/.test(nextValue) || !Number.isFinite(Number(nextValue))) {
        valueChangeTimeout.clear()
        return
      }
    }
    const newValue = currentVar.value_type === 'number' ? Number.parseFloat(nextValue) : nextValue
    scheduleValueChange(currentVar.id, newValue)
  }

  const jsonValueValidate = (nextJson: string, type: string) => {
    const result = validateInspectJsonValue(nextJson, type)
    updateDraft({
      json: nextJson,
      parseError: result.parseError,
      validationError: result.validationError,
    })
    return result.success
  }

  const handleEditorChange = (nextJson: string) => {
    if (isTruncated) return
    /* An invalid draft is what the user is looking at: the save left pending by the last valid
       edit must not land behind it and replace it with the stale value. */
    if (!jsonValueValidate(nextJson, currentVar.value_type)) {
      valueChangeTimeout.clear()
      return
    }
    const parsed = JSON.parse(nextJson)
    scheduleValueChange(currentVar.id, parsed)
  }

  const handleFileChange = (nextFiles: FileEntity[]) => {
    updateDraft({ fileValue: nextFiles })
    const processedFiles = getProcessedFiles(nextFiles)
    // check every file upload progress
    // invoke update api after every file uploaded
    if (!isFileValueUploaded(processedFiles)) return
    if (currentVar.value_type === 'file') scheduleValueChange(currentVar.id, processedFiles[0])
    if (currentVar.value_type === 'array[file]' || isSysFiles)
      scheduleValueChange(currentVar.id, processedFiles)
  }

  // get editor height
  useEffect(() => {
    if (contentContainerRef.current && errorMessageRef.current) {
      const errorMessageObserver = new ResizeObserver((entries) => {
        for (const entry of entries) {
          const errorHeight = entry.borderBoxSize?.[0]?.blockSize ?? entry.contentRect.height
          const height = Math.max(0, (contentContainerRef.current?.clientHeight ?? 0) - errorHeight)
          setEditorHeight(height)
        }
      })
      errorMessageObserver.observe(errorMessageRef.current)
      return () => {
        errorMessageObserver.disconnect()
      }
    }
  }, [setEditorHeight])

  return (
    <div ref={contentContainerRef} className="flex h-full flex-col">
      <div className={cn('relative grow')} style={{ height: `${editorHeight}px` }}>
        {showTextEditor && (
          <TextEditorSection
            currentVar={currentVar}
            value={value}
            textEditorDisabled={textEditorDisabled}
            isTruncated={isTruncated}
            onTextChange={handleTextChange}
          />
        )}
        {showBoolEditor && (
          <div className="w-73.75">
            <BoolValue
              value={currentVar.value as boolean}
              onChange={(newValue) => {
                updateDraft({ value: newValue })
                scheduleValueChange(currentVar.id, newValue)
              }}
            />
          </div>
        )}
        {showBoolArrayEditor && (
          <BoolArraySection
            values={currentVar.value as boolean[]}
            onChange={(newArray) => {
              updateDraft({ value: newArray })
              scheduleValueChange(currentVar.id, newArray)
            }}
          />
        )}
        {showJSONEditor && (
          <JsonEditorSection
            hasChunks={hasChunks}
            schemaType={currentVar.schemaType}
            valueType={currentVar.value_type}
            json={json}
            readonly={JSONEditorDisabled}
            isTruncated={isTruncated}
            onChange={handleEditorChange}
          />
        )}
        {showFileEditor && (
          <FileEditorSection
            currentVar={currentVar}
            fileValue={fileValue}
            fileUploadConfig={fileUploadConfig}
            textEditorDisabled={textEditorDisabled}
            onChange={handleFileChange}
          />
        )}
      </div>
      <div ref={errorMessageRef} className="shrink-0">
        <ErrorMessages parseError={parseError} validationError={validationError} />
      </div>
    </div>
  )
}

export default ValueContent
