import type { SelectProps } from '@langgenius/dify-ui/select'
import type { ReactElement } from 'react'
import type { SelectItem } from './form-input-item.helpers'
import { cn } from '@langgenius/dify-ui/cn'
import {
  SelectItem as DifySelectItem,
  Select,
  SelectIcon,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useTranslation } from 'react-i18next'
import { RetryButton } from '@/app/components/base/retry-button'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import CodeEditor from './editor/code-editor'

type DynamicOptionsErrorProps = {
  error: unknown
  isRetrying: boolean
  onRetry?: () => void
}

export function DynamicOptionsError({ error, isRetrying, onRetry }: DynamicOptionsErrorProps) {
  const { t } = useTranslation(['common'])
  const reason = useRequestErrorMessage(error)
  return (
    <div className="flex basis-full items-center gap-2">
      <div
        role="alert"
        className="min-w-0 grow system-xs-regular wrap-anywhere text-text-destructive-secondary"
      >
        <div>{t(($) => $['dynamicSelect.error'])}</div>
        <div>{reason}</div>
      </div>
      {onRetry && <RetryButton size="sm" isRetrying={isRetrying} onRetry={onRetry} />}
    </div>
  )
}

type MultiSelectFieldProps = {
  actionsRef?: SelectProps<string, true>['actionsRef']
  disabled: boolean
  isLoading?: boolean
  items: SelectItem[]
  onChange: (value: string[]) => void
  onOpenChange?: (open: boolean) => void
  placeholder?: string
  selectedLabel: string
  value: string[]
}

const LoadingIndicator = () => (
  <span
    aria-hidden="true"
    className="me-1 i-ri-loader-4-line size-3.5 shrink-0 animate-spin text-text-secondary motion-reduce:animate-none"
  />
)

export const MultiSelectField = ({
  actionsRef,
  disabled,
  isLoading = false,
  items,
  onChange,
  onOpenChange,
  placeholder,
  selectedLabel,
  value,
}: MultiSelectFieldProps) => {
  const textClassName = isLoading
    ? 'text-components-input-text-placeholder'
    : value.length > 0
      ? 'text-components-input-text-filled'
      : 'text-components-input-text-placeholder'

  const renderLabel = () => {
    if (isLoading) return 'Loading…'

    return selectedLabel || placeholder || 'Select options'
  }

  return (
    <Select
      multiple
      actionsRef={actionsRef}
      value={value}
      onValueChange={onChange}
      onOpenChange={onOpenChange}
      disabled={disabled}
    >
      <div className="min-w-0 grow">
        <SelectTrigger aria-label={placeholder || selectedLabel || 'Options'}>
          <SelectValue className={cn('flex items-center', textClassName)}>
            {isLoading && <LoadingIndicator />}
            <span className="min-w-0 truncate">{renderLabel()}</span>
          </SelectValue>
          <SelectIcon />
        </SelectTrigger>
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup className="w-(--anchor-width) bg-components-panel-bg-blur backdrop-blur-xs">
              <SelectList className="max-h-60">
                {items.map((item) => (
                  <DifySelectItem
                    key={item.value}
                    value={item.value}
                    className="h-auto py-2 ps-3 pe-9"
                  >
                    <div className="flex min-w-0 items-center">
                      {item.icon && (
                        <img
                          src={item.icon}
                          alt=""
                          width={16}
                          height={16}
                          className="me-2 size-4 shrink-0"
                        />
                      )}
                      <SelectItemText>{item.name}</SelectItemText>
                    </div>
                    <SelectItemIndicator />
                  </DifySelectItem>
                ))}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </div>
    </Select>
  )
}

type JsonEditorFieldProps = {
  readOnly?: boolean
  onChange: (value: string) => void
  placeholder?: ReactElement | string
  value: string
}

export const JsonEditorField = ({
  onChange,
  placeholder,
  value,
  readOnly,
}: JsonEditorFieldProps) => {
  return (
    <div className="mt-1 w-full">
      <CodeEditor
        readOnly={readOnly}
        title="JSON"
        value={value}
        isExpand
        isInNode
        language={CodeLanguage.json}
        onChange={onChange}
        className="w-full"
        placeholder={placeholder}
      />
    </div>
  )
}
