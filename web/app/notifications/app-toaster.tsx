'use client'

import type { ToasterProps, ToastManager } from '@langgenius/dify-ui/toast'
import { Toaster } from '@langgenius/dify-ui/toast'
import { useTranslation } from 'react-i18next'
import { manager } from '.'

export type AppToasterProps = Omit<ToasterProps, 'toastManager'> & {
  manager?: ToastManager
}

export function AppToaster({
  manager: toastManager = manager,
  timeout = 5000,
  limit = 3,
  labels,
  ...props
}: AppToasterProps) {
  const { t } = useTranslation(['common'])

  return (
    <Toaster
      {...props}
      toastManager={toastManager}
      timeout={timeout}
      limit={limit}
      labels={{
        viewport: labels?.viewport ?? (t(($) => $['toast.notifications']) || undefined),
        close: labels?.close ?? (t(($) => $['toast.close']) || undefined),
      }}
    />
  )
}
