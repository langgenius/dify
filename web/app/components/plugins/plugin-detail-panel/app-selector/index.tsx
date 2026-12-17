'use client'

import type { PopoverActions } from '@langgenius/dify-ui/popover'
import type { AppPickerItem } from './app-picker'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { skipToken, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useCallback, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import AppInputsPanel from './app-inputs-panel'
import { appListOptions } from './app-list-query'
import { AppPicker } from './app-picker'
import { AppTrigger } from './app-trigger'

export type AppSelectorValue = {
  app_id: string
  inputs: Record<string, unknown>
  files?: unknown[]
}

type AppSelectorProps = {
  value?: AppSelectorValue
  disabled?: boolean
  onSelect: (app: AppSelectorValue) => void
}

export function AppSelector({ value, disabled, onSelect }: AppSelectorProps) {
  const { t } = useTranslation(['app'])
  const pickerActionsRef = useRef<PopoverActions>(null)
  const [selectedApp, setSelectedApp] = useState<AppPickerItem>()
  const { data } = useInfiniteQuery(appListOptions())
  const pages = data?.pages
  const appId = value?.app_id
  const inputs = value?.inputs
  const files = value?.files

  const { data: selectedAppDetail } = useQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      input: appId ? { params: { app_id: appId } } : skipToken,
    }),
  )

  const currentAppInfo = useMemo(() => {
    if (!appId) return undefined

    return (
      selectedAppDetail ||
      (selectedApp?.id === appId ? selectedApp : undefined) ||
      pages?.flatMap((page) => page.data).find((app) => app.id === appId)
    )
  }, [appId, pages, selectedApp, selectedAppDetail])

  const handleSelectApp = useCallback(
    (app: AppPickerItem) => {
      setSelectedApp(app)
      pickerActionsRef.current?.close()
      const shouldClearValue = app.id !== value?.app_id

      onSelect({
        app_id: app.id,
        inputs: shouldClearValue ? {} : value?.inputs || {},
        files: shouldClearValue ? [] : value?.files || [],
      })
    },
    [onSelect, value?.app_id, value?.files, value?.inputs],
  )

  const handleFormChange = useCallback(
    (inputs: Record<string, unknown>) => {
      const newFiles = inputs['#image#']
      const nextInputs = { ...inputs }
      delete nextInputs['#image#']

      onSelect({
        app_id: value?.app_id || '',
        inputs: nextInputs,
        files: newFiles ? [newFiles] : value?.files || [],
      })
    },
    [onSelect, value?.app_id, value?.files],
  )

  const formattedInputs = useMemo(
    () => ({
      ...inputs,
      ...(files?.length ? { '#image#': files[0] } : {}),
    }),
    [inputs, files],
  )

  return (
    <Popover>
      <PopoverTrigger disabled={disabled} render={<AppTrigger appDetail={currentAppInfo} />} />
      <PopoverContent
        sideOffset={4}
        className="relative min-h-20 w-97.25 max-w-(--available-width) bg-components-panel-bg-blur backdrop-blur-xs"
      >
        <div className="flex flex-col gap-1 px-4 py-3">
          <PopoverTitle className="flex h-6 items-center system-sm-semibold text-text-secondary">
            {t(($) => $['appSelector.label'], { ns: 'app' })}
          </PopoverTitle>
          <Popover actionsRef={pickerActionsRef}>
            <PopoverTrigger render={<AppTrigger appDetail={currentAppInfo} />} />
            <PopoverContent
              align="center"
              sideOffset={4}
              className="relative flex max-h-[min(25rem,var(--available-height))] min-h-20 w-89 max-w-(--available-width) flex-col bg-components-panel-bg-blur backdrop-blur-xs"
            >
              <PopoverTitle className="sr-only">
                {t(($) => $['appSelector.label'], { ns: 'app' })}
              </PopoverTitle>
              <AppPicker value={currentAppInfo ?? null} onSelect={handleSelectApp} />
            </PopoverContent>
          </Popover>
        </div>
        {currentAppInfo && (
          <AppInputsPanel
            key={currentAppInfo.id}
            inputs={formattedInputs}
            appDetail={currentAppInfo}
            onFormChange={handleFormChange}
          />
        )}
      </PopoverContent>
    </Popover>
  )
}
