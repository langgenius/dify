'use client'

import type { ToasterProps, ToastManager } from '@langgenius/dify-ui/toast'
import { Toaster } from '@langgenius/dify-ui/toast'
import { useTranslation } from 'react-i18next'
import { manager } from '.'

export type AppToasterProps = {
  manager?: ToastManager
  timeout?: number
  limit?: number
  offset?: ToasterProps['offset']
  labels?: ToasterProps['labels']
}

export function AppToaster({
  manager: toastManager = manager,
  timeout = 5000,
  limit = 3,
  offset,
  labels,
}: AppToasterProps) {
  const { t } = useTranslation(['common'])

  return (
    <Toaster
      toastManager={toastManager}
      timeout={timeout}
      limit={limit}
      offset={offset}
      labels={{
        viewport: labels?.viewport ?? (t(($) => $['toast.notifications']) || undefined),
        close: labels?.close ?? (t(($) => $['toast.close']) || undefined),
      }}
    />
  )
}
