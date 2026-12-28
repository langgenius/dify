import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import {
  Popover,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { useIsMutating, useQuery } from '@tanstack/react-query'
import { useQueryState } from 'nuqs'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadError } from '@/app/components/base/load-error'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import { consoleQuery } from '@/service/console'
import { ApiBasedExtensionDialogContent } from './dialog-content'

type ApiBasedExtensionSelectorProps = {
  value: string
  onChange: (value: string) => void
}

export function ApiBasedExtensionSelector({ value, onChange }: ApiBasedExtensionSelectorProps) {
  const { t } = useTranslation(['common'])
  const [open, setOpen] = useState(false)
  const [addDialogHandle] = useState(() => createDialogHandle())
  const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)
  const extensionsQuery = useQuery(consoleQuery.apiBasedExtension.get.queryOptions())
  const isCreating =
    useIsMutating({
      mutationKey: consoleQuery.apiBasedExtension.post.key({ type: 'mutation' }),
    }) > 0
  const handleSelect = (id: string) => {
    onChange(id)
    setOpen(false)
  }

  const currentItem = extensionsQuery.data?.find((item) => item.id === value)

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger
          render={(props, state) => (
            <button
              {...props}
              type="button"
              className={cn('block w-full border-0 bg-transparent p-0 text-start', props.className)}
            >
              {currentItem ? (
                <div className="flex h-9 items-center justify-between rounded-lg bg-components-input-bg-normal ps-3 pe-2.5">
                  <div className="text-sm text-text-primary">{currentItem.name}</div>
                  <div className="flex items-center">
                    <div className="me-1.5 w-67.5 truncate text-end text-xs text-text-quaternary">
                      {currentItem.api_endpoint}
                    </div>
                    <span
                      className={cn(
                        'i-ri-arrow-down-s-line size-4 text-text-secondary',
                        !state.open && 'opacity-60',
                      )}
                      aria-hidden="true"
                    />
                  </div>
                </div>
              ) : (
                <div className="flex h-9 items-center justify-between rounded-lg bg-components-input-bg-normal ps-3 pe-2.5 text-sm text-text-quaternary">
                  {value && extensionsQuery.isLoadingError
                    ? t(($) => $['errorBoundary.title'], { ns: 'common' })
                    : t(($) => $['apiBasedExtension.selector.placeholder'], { ns: 'common' })}
                  <span
                    className={cn(
                      'i-ri-arrow-down-s-line h-4 w-4 text-text-secondary',
                      !state.open && 'opacity-60',
                    )}
                    aria-hidden="true"
                  />
                </div>
              )}
            </button>
          )}
        />
        <PopoverPortal>
          <PopoverPositioner align="start" sideOffset={4} className="w-[calc(100%-32px)] max-w-xl">
            <PopoverPopup className="rounded-xl border-0 bg-transparent p-0 shadow-none backdrop-blur-none">
              <div className="w-full rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg">
                <div className="p-1">
                  <div className="flex items-center justify-between px-3 pt-2 pb-1">
                    <div className="text-xs font-medium text-text-tertiary">
                      {t(($) => $['apiBasedExtension.selector.title'], { ns: 'common' })}
                    </div>
                    <button
                      type="button"
                      className="flex items-center border-none bg-transparent p-0 text-xs text-text-accent"
                      onClick={() => {
                        setOpen(false)
                        void setSettingsDestination('custom-endpoint')
                      }}
                    >
                      {t(($) => $['apiBasedExtension.selector.manage'], { ns: 'common' })}
                      <span
                        className="ms-0.5 i-custom-vender-line-arrows-arrow-up-right size-3 rtl:-scale-x-100"
                        aria-hidden="true"
                      />
                    </button>
                  </div>
                  <div className="max-h-62.5 overflow-y-auto">
                    {extensionsQuery.isPending && <LoadingPlaceholder className="py-4" />}
                    {extensionsQuery.isLoadingError && (
                      <LoadError onRetry={() => void extensionsQuery.refetch()} />
                    )}
                    {extensionsQuery.data?.map((item) => (
                      <button
                        type="button"
                        key={item.id}
                        className="w-full rounded-md border-none bg-transparent px-3 py-1.5 text-start hover:bg-state-base-hover"
                        onClick={() => handleSelect(item.id)}
                      >
                        <div className="text-sm text-text-primary">{item.name}</div>
                        <div className="text-xs text-text-tertiary">{item.api_endpoint}</div>
                      </button>
                    ))}
                  </div>
                </div>
                <div className="h-px bg-divider-regular" />
                <div className="p-1">
                  <button
                    type="button"
                    aria-haspopup="dialog"
                    className="flex h-8 w-full items-center border-none bg-transparent px-3 text-start text-sm text-text-accent"
                    onClick={() => {
                      setOpen(false)
                      addDialogHandle.open(null)
                    }}
                  >
                    <span className="me-2 i-ri-add-line size-4" aria-hidden="true" />
                    {t(($) => $['operation.add'], { ns: 'common' })}
                  </button>
                </div>
              </div>
            </PopoverPopup>
          </PopoverPositioner>
        </PopoverPortal>
      </Popover>
      <Dialog
        handle={addDialogHandle}
        disablePointerDismissal
        onOpenChange={(nextOpen, details) => {
          if (!nextOpen && isCreating && details.reason !== 'imperative-action') details.cancel()
        }}
      >
        <ApiBasedExtensionDialogContent onSaved={() => addDialogHandle.close()} />
      </Dialog>
    </>
  )
}
