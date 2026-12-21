'use client'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid } from 'uuid'

export type HeaderItem = {
  id: string
  key: string
  value: string
}

type Props = {
  headersItems: HeaderItem[]
  onChange: (headerItems: HeaderItem[]) => void
  readonly?: boolean
  isMasked?: boolean
}

const HeadersInput = ({ headersItems, onChange, readonly = false, isMasked = false }: Props) => {
  const { t } = useTranslation(['common', 'tools'])

  const handleItemChange = (index: number, field: 'key' | 'value', value: string) => {
    const newItems = [...headersItems]
    newItems[index] = { ...newItems[index]!, [field]: value }

    onChange(newItems)
  }

  const handleRemoveItem = (index: number) => {
    const newItems = headersItems.filter((_, i) => i !== index)

    onChange(newItems)
  }

  const handleAddItem = () => {
    const newItems = [...headersItems, { id: uuid(), key: '', value: '' }]

    onChange(newItems)
  }

  if (headersItems.length === 0) {
    return (
      <div className="space-y-2">
        <div className="body-xs-regular text-text-tertiary">
          {t(($) => $['mcp.modal.noHeaders'], { ns: 'tools' })}
        </div>
        {!readonly && (
          <Button variant="secondary" size="sm" onClick={handleAddItem} className="w-full">
            <span aria-hidden="true" className="i-ri-add-line size-4" />
            {t(($) => $['mcp.modal.addHeader'], { ns: 'tools' })}
          </Button>
        )}
      </div>
    )
  }

  return (
    <div className="space-y-2">
      {isMasked && (
        <div className="body-xs-regular text-text-tertiary">
          {t(($) => $['mcp.modal.maskedHeadersTip'], { ns: 'tools' })}
        </div>
      )}
      <div className="rounded-lg border border-divider-regular">
        <div className="flex h-7 items-center system-xs-medium-uppercase leading-7 text-text-tertiary">
          <div className="h-full w-1/2 border-e border-divider-regular ps-3">
            {t(($) => $['mcp.modal.headerKey'], { ns: 'tools' })}
          </div>
          <div className="h-full w-1/2 ps-3">
            {t(($) => $['mcp.modal.headerValue'], { ns: 'tools' })}
          </div>
        </div>
        {headersItems.map((item, index) => (
          <div
            key={item.id}
            className={cn(
              'group relative flex min-h-7 border-t border-divider-regular last:rounded-b-[7px]',
              !readonly && 'hover:bg-state-base-hover',
            )}
          >
            <div className="w-1/2 shrink-0 border-e border-divider-regular ps-3 group-last:rounded-es-[7px] has-[input:focus]:outline-2 has-[input:focus]:-outline-offset-2 has-[input:focus]:outline-state-accent-solid has-[input:focus]:outline-solid">
              <input
                type="text"
                aria-label={t(($) => $['mcp.modal.headerKey'], { ns: 'tools' })}
                value={item.key}
                onChange={(e) => handleItemChange(index, 'key', e.target.value)}
                placeholder={t(($) => $['mcp.modal.headerKeyPlaceholder'], { ns: 'tools' })}
                readOnly={readonly}
                className="h-7 w-full min-w-0 bg-transparent p-0 system-sm-regular text-text-secondary caret-primary-600 outline-none placeholder:text-text-quaternary"
              />
            </div>
            <div
              className={cn(
                'w-1/2 shrink-0 ps-3 group-last:rounded-ee-[7px] has-[input:focus]:outline-2 has-[input:focus]:-outline-offset-2 has-[input:focus]:outline-state-accent-solid has-[input:focus]:outline-solid',
                !readonly && 'pe-8',
              )}
            >
              <input
                type="text"
                aria-label={t(($) => $['mcp.modal.headerValue'], { ns: 'tools' })}
                value={item.value}
                onChange={(e) => handleItemChange(index, 'value', e.target.value)}
                placeholder={t(($) => $['mcp.modal.headerValuePlaceholder'], { ns: 'tools' })}
                readOnly={readonly}
                className="h-7 w-full min-w-0 bg-transparent p-0 system-sm-regular text-text-secondary caret-primary-600 outline-none placeholder:text-text-quaternary"
              />
            </div>
            {!readonly && (
              <div className="absolute inset-e-2 top-1/2 -translate-y-1/2 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100">
                <IconButton
                  size="sm"
                  tone="destructive"
                  aria-label={`${t(($) => $['operation.delete'], { ns: 'common' })} ${item.key.trim() || t(($) => $['mcp.modal.headerKey'], { ns: 'tools' })} ${index + 1}`}
                  onClick={() => handleRemoveItem(index)}
                >
                  <span aria-hidden="true" className="i-ri-delete-bin-line size-3.5" />
                </IconButton>
              </div>
            )}
          </div>
        ))}
      </div>
      {!readonly && (
        <Button variant="secondary" size="sm" onClick={handleAddItem} className="w-full">
          <span aria-hidden="true" className="i-ri-add-line size-4" />
          {t(($) => $['mcp.modal.addHeader'], { ns: 'tools' })}
        </Button>
      )}
    </div>
  )
}

export default memo(HeadersInput)
