import type { InputVar } from '../../../../types'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Input } from '@langgenius/dify-ui/input'
import { NumberField, NumberFieldGroup, NumberFieldInput } from '@langgenius/dify-ui/number-field'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { produce } from 'immer'
import { memo, useEffect, useId, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import FileUploaderInAttachmentWrapper from '@/app/components/base/file-uploader/file-uploader-in-attachment'
import TextGenerationImageUploader from '@/app/components/base/image-uploader/text-generation-image-uploader'
import { FILE_EXTS } from '@/app/components/base/prompt-editor/constants'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import { VarBlockIcon } from '@/app/components/workflow/var-block-icon'
import { Resolution, TransferMethod } from '@/types/app'
import { BlockEnum, InputVarType, SupportUploadFileTypes } from '../../../../types'
import { CodeLanguage } from '../../../code/types'
import CodeEditor from '../editor/code-editor'
import TextEditor from '../editor/text-editor'
import BoolInput from './bool-input'

type Props = {
  payload: InputVar
  value: any
  onChange: (value: any) => void
  className?: string
  focusOnMount?: boolean
  inStepRun?: boolean
}

const FormItem = ({
  payload,
  value,
  onChange,
  className,
  focusOnMount,
  inStepRun = false,
}: Props) => {
  const collectionInputTypes: readonly InputVarType[] = [
    InputVarType.contexts,
    InputVarType.iterator,
  ]

  const { t } = useTranslation(['appDebug', 'common', 'workflow'])
  const labelId = useId()
  const { type } = payload
  const focusTargetRef = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null)
  const focusedTypeRef = useRef<typeof type | null>(null)
  useEffect(() => {
    if (!focusOnMount) {
      focusedTypeRef.current = null
      return
    }
    // Each input type renders its own control, so focus again only when the type changes.
    if (focusedTypeRef.current === type) return
    focusedTypeRef.current = type
    focusTargetRef.current?.focus()
  }, [focusOnMount, type])
  const fileSettings = useHooksStore((s) => s.fileSettings)
  const jsonSchemaPlaceholder = useMemo(() => {
    const schema = (payload as any)?.json_schema
    if (!schema) return ''
    return typeof schema === 'string' ? schema : JSON.stringify(schema, null, 2)
  }, [payload])

  const handleArrayItemChange = (index: number) => {
    return (newValue: any) => {
      const newValues = produce(value, (draft: any) => {
        draft[index] = newValue
      })
      onChange(newValues)
    }
  }

  const handleArrayItemRemove = (index: number) => {
    return () => {
      const newValues = produce(value, (draft: any) => {
        draft.splice(index, 1)
      })
      onChange(newValues)
    }
  }
  const nodeKey = (() => {
    if (typeof payload.label === 'object') {
      const { nodeType, nodeName, variable, isChatVar } = payload.label
      return (
        <div className="flex h-full items-center">
          {!isChatVar && (
            <div className="flex items-center">
              <div className="p-px">
                <VarBlockIcon type={nodeType || BlockEnum.Start} />
              </div>
              <div
                className="mx-0.5 max-w-37.5 truncate text-xs font-medium text-text-secondary"
                title={nodeName}
              >
                {nodeName}
              </div>
              <span aria-hidden className="me-0.5 i-custom-public-common-line-3 h-3 w-1.25" />
            </div>
          )}
          <div className="flex items-center text-primary-600">
            {!isChatVar && (
              <span
                aria-hidden
                className="i-custom-vender-solid-development-variable-02 size-3.5"
              />
            )}
            {isChatVar && (
              <span
                aria-hidden
                className="i-custom-vender-line-others-bubble-x size-3.5 text-util-colors-teal-teal-700"
              />
            )}
            <div
              className={cn(
                'ms-0.5 max-w-37.5 truncate text-xs font-medium',
                isChatVar && 'text-text-secondary',
              )}
              title={variable}
            >
              {variable}
            </div>
          </div>
        </div>
      )
    }
    return ''
  })()

  const isBooleanType = type === InputVarType.checkbox
  const isArrayLikeType = collectionInputTypes.includes(type)
  const isContext = type === InputVarType.contexts
  const isIterator = type === InputVarType.iterator
  const isIteratorItemFile = isIterator && payload.isFileItem
  const singleFileValue = useMemo(() => {
    if (payload.variable === '#files#') return value || []

    return value ? [value] : []
  }, [payload.variable, value])
  const handleSingleFileChange = (files: FileEntity[]) => {
    if (payload.variable === '#files#') onChange(files)
    else if (files.length) onChange(files[0])
    else onChange(null)
  }

  return (
    <div className={cn(className)}>
      {!isArrayLikeType && !isBooleanType && (
        <div className="mb-1 flex h-6 items-center gap-1 system-sm-semibold text-text-secondary">
          <div id={labelId} className="truncate">
            {typeof payload.label === 'object' ? nodeKey : payload.label}
          </div>
          {payload.hide === true ? (
            <span className="system-xs-regular text-text-tertiary">
              {t(($) => $['panel.optional_and_hidden'], { ns: 'workflow' })}
            </span>
          ) : (
            !payload.required && (
              <span className="system-xs-regular text-text-tertiary">
                {t(($) => $['panel.optional'], { ns: 'workflow' })}
              </span>
            )
          )}
        </div>
      )}
      <div className="grow">
        {type === InputVarType.textInput && (
          <Input
            ref={(el) => {
              focusTargetRef.current = el
            }}
            name={payload.variable}
            aria-labelledby={labelId}
            value={value || ''}
            onValueChange={(value) => onChange(value)}
            placeholder={typeof payload.label === 'object' ? payload.label.variable : payload.label}
          />
        )}

        {type === InputVarType.number && (
          <NumberField
            step="any"
            name={payload.variable}
            value={value == null || value === '' ? null : Number(value)}
            onValueChange={(value) => onChange(value)}
          >
            <NumberFieldGroup>
              <NumberFieldInput
                ref={(el) => {
                  focusTargetRef.current = el
                }}
                aria-labelledby={labelId}
                placeholder={
                  typeof payload.label === 'object' ? payload.label.variable : payload.label
                }
              />
            </NumberFieldGroup>
          </NumberField>
        )}

        {type === InputVarType.paragraph && (
          <Textarea
            ref={(el) => {
              focusTargetRef.current = el
            }}
            aria-labelledby={labelId}
            value={value || ''}
            onValueChange={(value) => onChange(value)}
            placeholder={typeof payload.label === 'object' ? payload.label.variable : payload.label}
          />
        )}

        {type === InputVarType.select && (
          <Select<string>
            value={value || payload.default || null}
            onValueChange={(nextValue) => {
              if (!nextValue) return
              onChange(nextValue)
            }}
          >
            <SelectTrigger>
              <SelectValue placeholder={t(($) => $['placeholder.select'], { ns: 'common' })} />
              <SelectIcon />
            </SelectTrigger>
            <SelectContent>
              {(payload.options || []).map((option) => (
                <SelectItem key={option} value={option}>
                  <SelectItemText>{option}</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}

        {isBooleanType && (
          <BoolInput
            name={typeof payload.label === 'object' ? nodeKey : payload.label}
            value={!!value}
            required={payload.required}
            onChange={onChange}
          />
        )}

        {type === InputVarType.json && (
          <CodeEditor
            value={value}
            title={<span>JSON</span>}
            language={CodeLanguage.json}
            onChange={onChange}
          />
        )}
        {type === InputVarType.jsonObject && (
          <CodeEditor
            value={value}
            language={CodeLanguage.json}
            onChange={onChange}
            noWrapper
            className="bg h-20 overflow-y-auto rounded-[10px] bg-components-input-bg-normal p-1"
            placeholder={<div className="whitespace-pre">{jsonSchemaPlaceholder}</div>}
          />
        )}
        {type === InputVarType.singleFile && (
          <FileUploaderInAttachmentWrapper
            value={singleFileValue}
            onChange={handleSingleFileChange}
            fileConfig={{
              allowed_file_types:
                inStepRun &&
                (!payload.allowed_file_types || payload.allowed_file_types.length === 0)
                  ? [
                      SupportUploadFileTypes.image,
                      SupportUploadFileTypes.document,
                      SupportUploadFileTypes.audio,
                      SupportUploadFileTypes.video,
                    ]
                  : payload.allowed_file_types,
              allowed_file_extensions:
                inStepRun &&
                (!payload.allowed_file_extensions || payload.allowed_file_extensions.length === 0)
                  ? [
                      ...(FILE_EXTS[SupportUploadFileTypes.image] ?? []),
                      ...(FILE_EXTS[SupportUploadFileTypes.document] ?? []),
                      ...(FILE_EXTS[SupportUploadFileTypes.audio] ?? []),
                      ...(FILE_EXTS[SupportUploadFileTypes.video] ?? []),
                    ]
                  : payload.allowed_file_extensions,
              allowed_file_upload_methods: inStepRun
                ? [TransferMethod.local_file, TransferMethod.remote_url]
                : payload.allowed_file_upload_methods,
              number_limits: 1,
              fileUploadConfig: fileSettings?.fileUploadConfig,
            }}
          />
        )}
        {(type === InputVarType.multiFiles || isIteratorItemFile) && (
          <FileUploaderInAttachmentWrapper
            value={value}
            onChange={(files) => onChange(files)}
            fileConfig={{
              allowed_file_types:
                (inStepRun || isIteratorItemFile) &&
                (!payload.allowed_file_types || payload.allowed_file_types.length === 0)
                  ? [
                      SupportUploadFileTypes.image,
                      SupportUploadFileTypes.document,
                      SupportUploadFileTypes.audio,
                      SupportUploadFileTypes.video,
                    ]
                  : payload.allowed_file_types,
              allowed_file_extensions:
                (inStepRun || isIteratorItemFile) &&
                (!payload.allowed_file_extensions || payload.allowed_file_extensions.length === 0)
                  ? [
                      ...(FILE_EXTS[SupportUploadFileTypes.image] ?? []),
                      ...(FILE_EXTS[SupportUploadFileTypes.document] ?? []),
                      ...(FILE_EXTS[SupportUploadFileTypes.audio] ?? []),
                      ...(FILE_EXTS[SupportUploadFileTypes.video] ?? []),
                    ]
                  : payload.allowed_file_extensions,
              allowed_file_upload_methods:
                inStepRun || isIteratorItemFile
                  ? [TransferMethod.local_file, TransferMethod.remote_url]
                  : payload.allowed_file_upload_methods,
              number_limits: inStepRun || isIteratorItemFile ? 5 : payload.max_length,
              fileUploadConfig: fileSettings?.fileUploadConfig,
            }}
          />
        )}
        {type === InputVarType.files && (
          <TextGenerationImageUploader
            settings={
              {
                ...fileSettings,
                detail: fileSettings?.image?.detail || Resolution.high,
                transfer_methods: fileSettings?.allowed_file_upload_methods || [],
              } as any
            }
            onFilesChange={(files) =>
              onChange(
                files
                  .filter((file) => file.progress !== -1)
                  .map((fileItem) => ({
                    type: 'image',
                    transfer_method: fileItem.type,
                    url: fileItem.url,
                    upload_file_id: fileItem.fileId,
                  })),
              )
            }
          />
        )}

        {isContext && (
          <div className="space-y-2">
            {(value || []).map((item: any, index: number) => (
              <CodeEditor
                key={index}
                value={item}
                title={<span>JSON</span>}
                headerRight={
                  value.length > 1 ? (
                    <button
                      type="button"
                      aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
                      className="me-1 flex text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                      onClick={handleArrayItemRemove(index)}
                    >
                      <span aria-hidden="true" className="i-ri-delete-bin-line size-3.5" />
                    </button>
                  ) : undefined
                }
                language={CodeLanguage.json}
                onChange={handleArrayItemChange(index)}
              />
            ))}
          </div>
        )}

        {isIterator && !isIteratorItemFile && (
          <div className="space-y-2">
            {(value || []).map((item: any, index: number) => (
              <TextEditor
                key={index}
                isInNode
                value={item}
                title={
                  <span>
                    {t(($) => $['variableConfig.content'], { ns: 'appDebug' })} {index + 1}{' '}
                  </span>
                }
                onChange={handleArrayItemChange(index)}
                headerRight={
                  value.length > 1 ? (
                    <button
                      type="button"
                      aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
                      className="me-1 flex text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                      onClick={handleArrayItemRemove(index)}
                    >
                      <span aria-hidden="true" className="i-ri-delete-bin-line size-3.5" />
                    </button>
                  ) : undefined
                }
              />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
export default memo(FormItem)
