import type { TFunction } from 'i18next'
import type { FormInputItem } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Select,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { TransferMethod } from '@/types/app'
import {
  isDateFormInput,
  isDateTimeFormInput,
  isFileFormInput,
  isFileListFormInput,
  isSelectFormInput,
} from '../types'

const replaceNodeIdsWithNames = (path: string, nodeName: (nodeId: string) => string) => {
  return path.replace(/#([^#.]+)([.#])/g, (_, nodeId: string, separator: string) => {
    return `#${nodeName(nodeId)}${separator}`
  })
}

const formatVariablePath = (path: string) => {
  return path.replaceAll('.', '/').replace('{{#', '{{').replace('#}}', '}}')
}

const sourceToVariablePath = (
  source: { selector: string[] },
  nodeName: (nodeId: string) => string,
) => {
  if (!source.selector.length) return ''

  const path = `{{#${source.selector.join('.')}#}}`
  return replaceNodeIdsWithNames(path, nodeName)
}

export const Variable: React.FC<{ path: string }> = ({ path }) => {
  return <span className="text-text-accent">{formatVariablePath(path)}</span>
}

const SelectPreview: React.FC<{ label: string; options: string[] }> = ({ label, options }) => {
  const [value, setValue] = React.useState(options[0] || label)

  return (
    <div data-testid="human-input-note-select-preview" className="my-3">
      <Select value={value} onValueChange={(nextValue) => nextValue && setValue(nextValue)}>
        <SelectTrigger
          size="large"
          className="w-full rounded-[10px]"
          aria-label="human-input-note-select"
        >
          <SelectValue />
        </SelectTrigger>
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup>
              <SelectList className="max-h-35 overflow-y-auto">
                {options.map((option) => (
                  <SelectItem key={option} value={option}>
                    <SelectItemText>{option}</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                ))}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </div>
  )
}

const FileUploadPreview: React.FC<{ methods: TransferMethod[]; t: TFunction<['common']> }> = ({
  methods,
  t,
}) => {
  const normalizedMethods = methods.length
    ? methods
    : [TransferMethod.local_file, TransferMethod.remote_url]
  const actions = [
    normalizedMethods.includes(TransferMethod.local_file) && {
      iconClassName: 'i-ri-upload-cloud-2-line',
      label: t(($) => $['fileUploader.uploadFromComputer'], { ns: 'common' }),
    },
    normalizedMethods.includes(TransferMethod.remote_url) && {
      iconClassName: 'i-ri-link',
      label: t(($) => $['fileUploader.pasteFileLink'], { ns: 'common' }),
    },
  ].filter(Boolean) as Array<{ iconClassName: string; label: string }>

  return (
    <div
      data-testid="human-input-note-file-preview"
      className={cn('my-3 grid gap-2', actions.length > 1 ? 'grid-cols-2' : 'grid-cols-1')}
    >
      {actions.map((action) => (
        <div
          key={action.label}
          className="flex h-10 items-center justify-center rounded-xl bg-components-input-bg-normal px-3"
        >
          <span className={cn('me-2 size-5 shrink-0 text-text-tertiary', action.iconClassName)} />
          <span className="truncate system-sm-medium text-text-tertiary">{action.label}</span>
        </div>
      ))}
    </div>
  )
}

export const Note: React.FC<{ input: FormInputItem; nodeName: (nodeId: string) => string }> = ({
  input,
  nodeName,
}) => {
  const { t } = useTranslation(['common', 'appDebug', 'workflow', 'workflowHumanInput'])
  if (isSelectFormInput(input)) {
    const isVariable = input.option_source.type === 'variable'
    if (isVariable) {
      const variablePath = sourceToVariablePath(input.option_source, nodeName)
      return (
        <div className="my-3 rounded-[10px] bg-components-input-bg-normal px-2.5 py-2">
          {variablePath ? (
            <Variable path={variablePath} />
          ) : (
            <span>
              {t(($) => $['nodes.humanInput.insertInputField.variable'], {
                ns: 'workflowHumanInput',
              })}
            </span>
          )}
        </div>
      )
    }

    const label =
      input.option_source.value[0] || t(($) => $['variableConfig.select'], { ns: 'appDebug' })
    return <SelectPreview label={label} options={input.option_source.value} />
  }

  if (isFileFormInput(input)) {
    return <FileUploadPreview methods={input.allowed_file_upload_methods} t={t} />
  }

  if (isFileListFormInput(input)) {
    return <FileUploadPreview methods={input.allowed_file_upload_methods} t={t} />
  }

  const defaultValue = input.default
  const isVariable = defaultValue?.type === 'variable'
  const newPath = defaultValue ? sourceToVariablePath(defaultValue, nodeName) : ''
  if (isDateFormInput(input) || isDateTimeFormInput(input)) {
    const placeholder = isDateTimeFormInput(input) ? 'YYYY-MM-DD HH:mm' : 'YYYY-MM-DD'
    return (
      <div className="my-3 flex items-center justify-between rounded-[10px] bg-components-input-bg-normal px-2.5 py-2">
        {isVariable ? (
          <Variable path={newPath} />
        ) : (
          <span className={defaultValue?.value ? '' : 'text-text-quaternary'}>
            {defaultValue?.value || placeholder}
          </span>
        )}
      </div>
    )
  }

  return (
    <div className="my-3 rounded-[10px] bg-components-input-bg-normal px-2.5 py-2">
      {isVariable ? <Variable path={newPath} /> : <span>{defaultValue?.value ?? ''}</span>}
    </div>
  )
}
