'use client'

import type { PopoverActions } from '@langgenius/dify-ui/popover'
import type { DocumentMetadataField, DocumentMetadataType } from './editor-model'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Combobox,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemText,
  ComboboxList,
  ComboboxSeparator,
} from '@langgenius/dify-ui/combobox'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { DocumentMetadataCreateForm } from './create-form'

const metadataTypeIcon = {
  number: 'i-ri-hashtag',
  string: 'i-ri-text-snippet',
  time: 'i-ri-time-line',
} satisfies Record<DocumentMetadataType, string>

function focusSearchInput(input: HTMLInputElement | null) {
  input?.focus()
}

type DocumentMetadataPickerProps = {
  allowedExistingName?: string
  creating: boolean
  disabled?: boolean
  error?: unknown
  fields: DocumentMetadataField[]
  loading: boolean
  onCreate: (name: string, type: DocumentMetadataType) => Promise<void>
  onManage: () => void
  onRetry: () => void
  onSelect: (field: DocumentMetadataField) => void
}

function DocumentMetadataPickerBody({
  allowedExistingName,
  creating,
  error,
  fields,
  loading,
  onClose,
  onCreate,
  onManage,
  onRetry,
  onSelect,
}: Omit<DocumentMetadataPickerProps, 'disabled'> & {
  onClose: () => void
}) {
  const { t } = useTranslation(['knowledgeCitation', 'dataset'])
  const { t: tCommon } = useTranslation(['common'])
  const describeRequestError = useRequestErrorDescriber()
  const failed = error != null
  const [view, setView] = useState<'create' | 'select'>('select')

  return (
    <>
      <PopoverTitle className="sr-only">
        {view === 'select'
          ? t(($) => $['metadata.addMetadata'], { ns: 'dataset' })
          : t(($) => $['metadata.createMetadata.title'], { ns: 'dataset' })}
      </PopoverTitle>
      {view === 'select' ? (
        <Combobox<DocumentMetadataField>
          inline
          open
          items={fields}
          itemToStringLabel={(field) => field.name}
          onValueChange={(field) => {
            if (!field) return
            onSelect(field)
            onClose()
          }}
          value={null}
        >
          <div className="p-2 pb-1">
            <ComboboxInputGroup>
              <span aria-hidden className="i-ri-search-line size-4 shrink-0 text-text-tertiary" />
              <ComboboxInput
                ref={focusSearchInput}
                aria-label={t(($) => $['metadata.selectMetadata.search'], { ns: 'dataset' })}
                placeholder={t(($) => $['metadata.selectMetadata.search'], { ns: 'dataset' })}
              />
            </ComboboxInputGroup>
          </div>
          {!loading && !failed && (
            <ComboboxList<DocumentMetadataField>>
              {(field) => (
                <ComboboxItem key={field.name} value={field}>
                  <ComboboxItemText className="flex min-w-0 items-center gap-1.5 px-0">
                    <span
                      aria-hidden
                      className={cn(metadataTypeIcon[field.type], 'size-3.5 shrink-0')}
                    />
                    <span className="min-w-0 grow truncate">{field.name}</span>
                  </ComboboxItemText>
                  <span className="shrink-0 system-xs-regular text-text-tertiary">
                    {t(($) => $[`metadata.type.${field.type}`], { ns: 'dataset' })}
                  </span>
                </ComboboxItem>
              )}
            </ComboboxList>
          )}
          {loading && (
            <div
              role="status"
              className="flex h-20 items-center justify-center gap-2 system-xs-regular text-text-tertiary"
            >
              <span aria-hidden className="i-ri-loader-2-line size-4 animate-spin" />
              {tCommon(($) => $.loading)}
            </div>
          )}
          {failed && !loading && (
            <div className="flex h-20 flex-col items-center justify-center gap-1 px-3 text-center">
              <span role="status" className="system-xs-regular text-text-tertiary">
                {describeRequestError(
                  error,
                  t(($) => $.documentLoadErrorDescription, { ns: 'knowledgeCitation' }),
                )}
              </span>
              <Button onClick={onRetry} size="sm" variant="ghost">
                {tCommon(($) => $['operation.retry'])}
              </Button>
            </div>
          )}
          {!loading && !failed && <ComboboxEmpty>{tCommon(($) => $.noData)}</ComboboxEmpty>}
          <ComboboxSeparator />
          <div className="flex items-center justify-between p-1">
            <Button
              variant="ghost"
              className="min-w-0 px-2"
              disabled={loading || failed}
              onClick={() => {
                setView('create')
              }}
            >
              <span aria-hidden className="i-ri-add-line size-4 text-text-tertiary" />
              <span className="truncate">
                {t(($) => $['metadata.selectMetadata.newAction'], { ns: 'dataset' })}
              </span>
            </Button>
            <div className="flex h-8 shrink-0 items-center">
              <div className="mx-1 h-3 w-px bg-divider-regular" />
              <Button
                variant="ghost"
                className="px-2"
                onClick={() => {
                  onClose()
                  onManage()
                }}
              >
                {t(($) => $['metadata.selectMetadata.manageAction'], { ns: 'dataset' })}
                <span aria-hidden className="i-ri-arrow-right-up-line size-4 text-text-tertiary" />
              </Button>
            </div>
          </div>
        </Combobox>
      ) : (
        <DocumentMetadataCreateForm
          allowedExistingName={allowedExistingName}
          fields={fields}
          pending={creating}
          onClose={() => setView('select')}
          onCreate={async (name, type) => {
            await onCreate(name, type)
            return true
          }}
        />
      )}
    </>
  )
}

export function DocumentMetadataPicker({
  allowedExistingName,
  creating,
  disabled = false,
  error,
  fields,
  loading,
  onCreate,
  onManage,
  onRetry,
  onSelect,
}: DocumentMetadataPickerProps) {
  const { t } = useTranslation(['dataset'])
  const popoverActionsRef = useRef<PopoverActions>(null)

  return (
    <Popover actionsRef={popoverActionsRef}>
      <PopoverTrigger
        render={
          <Button variant="tertiary" size="sm" className="w-full" disabled={disabled}>
            <span aria-hidden className="i-ri-add-line size-3.5" />
            <span className="truncate">
              {t(($) => $['metadata.addMetadata'], { ns: 'dataset' })}
            </span>
          </Button>
        }
      />
      <PopoverContent
        alignOffset={4}
        side="left"
        align="start"
        className="w-80 max-w-(--available-width) bg-components-panel-bg-blur backdrop-blur-[5px]"
        sideOffset={-38}
      >
        <DocumentMetadataPickerBody
          allowedExistingName={allowedExistingName}
          creating={creating}
          error={error}
          fields={fields}
          loading={loading}
          onClose={() => popoverActionsRef.current?.close()}
          onCreate={onCreate}
          onManage={onManage}
          onRetry={onRetry}
          onSelect={onSelect}
        />
      </PopoverContent>
    </Popover>
  )
}
