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
import { useRef, useState } from 'react'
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

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && details.reason !== 'imperative-action' && loadingRef.current) {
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
}: BlankAppFormProps & {
  nameInputRef: RefObject<HTMLInputElement | null>
  loadingRef: RefObject<boolean | null>
}) {
  const { t } = useTranslation(['app'])
  const [mode, setMode] = useState(defaultMode)
  return (
    <AppCreationFlow loadingRef={loadingRef}>
      {({ onCreateBlank, loading, error }) => (
        <AppMetadataForm
          operation="create"
          title={t(($) => $['newApp.startFromBlank'], { ns: 'app' })}
          appDetail={blankApp}
          nameInputRef={nameInputRef}
          isPending={loading}
          error={error}
          onSubmit={({ name, description, icon_type, icon, icon_background }) =>
            onCreateBlank(mode, { name, description, icon_type, icon, icon_background })
          }
        >
          <Select<AppType>
            value={mode}
            onValueChange={(value) => setMode(value ?? defaultMode)}
            disabled={loading}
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
          <Button type="button" variant="ghost" disabled={loading} onClick={onCreateTemplate}>
            {t(($) => $['newApp.menu.startFromTemplate'], { ns: 'app' })}
          </Button>
        </AppMetadataForm>
      )}
    </AppCreationFlow>
  )
}
