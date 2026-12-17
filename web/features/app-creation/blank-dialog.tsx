'use client'

import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { RefObject } from 'react'
import type { AppType } from '@/app/components/apps/app-type'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AppMetadataForm } from '@/app/components/app/app-metadata'
import { AppTypeLabel } from '@/app/components/app/type-selector'
import { APP_TYPES } from '@/app/components/apps/app-type'
import { AppCreationFlow } from './entry'

const blankApp = {
  name: '',
  description: '',
  icon_type: 'emoji',
  icon: '\u{1F916}',
  icon_background: '#FFEAD5',
  icon_url: null,
} as const

type BlankAppFormProps = {
  defaultMode: AppType
  onCreateTemplate: () => void
}

export default function BlankAppDialog({
  open,
  onOpenChange,
  ...formProps
}: BlankAppFormProps & Pick<DialogProps, 'open' | 'onOpenChange'>) {
  const nameInputRef = useRef<HTMLInputElement>(null)
  const loadingRef = useRef(false)
  const preparingRef = useRef(false)

  return (
    <Dialog
      open={open}
      disablePointerDismissal
      onOpenChange={(nextOpen, details) => {
        if (
          !nextOpen &&
          details.reason !== 'imperative-action' &&
          (loadingRef.current || preparingRef.current)
        ) {
          details.cancel()
          return
        }
        onOpenChange?.(nextOpen, details)
      }}
    >
      <DialogContent initialFocus={nameInputRef}>
        <BlankAppForm
          key={formProps.defaultMode}
          {...formProps}
          nameInputRef={nameInputRef}
          loadingRef={loadingRef}
          preparingRef={preparingRef}
        />
      </DialogContent>
    </Dialog>
  )
}

function BlankAppForm({
  defaultMode,
  onCreateTemplate,
  nameInputRef,
  loadingRef,
  preparingRef,
}: BlankAppFormProps & {
  nameInputRef: RefObject<HTMLInputElement | null>
  loadingRef: RefObject<boolean | null>
  preparingRef: RefObject<boolean>
}) {
  const { t } = useTranslation(['app'])
  const [mode, setMode] = useState(defaultMode)
  const [isPreparing, setIsPreparing] = useState(false)
  const handlePreparingChange = useCallback(
    (preparing: boolean) => {
      preparingRef.current = preparing
      setIsPreparing(preparing)
    },
    [preparingRef],
  )

  return (
    <AppCreationFlow loadingRef={loadingRef}>
      {({ onCreateBlank, loading, error }) => {
        const busy = loading || isPreparing
        return (
          <AppMetadataForm
            operation="create"
            autoGenerateIcon
            title={t(($) => $['newApp.startFromBlank'], { ns: 'app' })}
            appDetail={blankApp}
            nameInputRef={nameInputRef}
            isPending={loading}
            onPreparingChange={handlePreparingChange}
            error={error}
            onSubmit={({ name, description, icon_type, icon, icon_background }) =>
              onCreateBlank(mode, { name, description, icon_type, icon, icon_background })
            }
          >
            <Select<AppType>
              value={mode}
              onValueChange={(value) => setMode(value ?? defaultMode)}
              disabled={busy}
            >
              <SelectLabel>{t(($) => $['studio.filters.types'], { ns: 'app' })}</SelectLabel>
              <SelectTrigger>
                <SelectValue>
                  <AppTypeLabel type={mode} />
                </SelectValue>
                <SelectIcon />
              </SelectTrigger>
              <SelectContent>
                {APP_TYPES.map((type) => (
                  <SelectItem key={type} value={type}>
                    <AppTypeLabel type={type} />
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button type="button" variant="ghost" disabled={busy} onClick={onCreateTemplate}>
              {t(($) => $['newApp.menu.startFromTemplate'], { ns: 'app' })}
            </Button>
          </AppMetadataForm>
        )
      }}
    </AppCreationFlow>
  )
}
