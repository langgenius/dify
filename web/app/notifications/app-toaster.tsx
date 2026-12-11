'use client'

import type { ToasterProps } from '@langgenius/dify-ui/toast'
import { Toaster } from '@langgenius/dify-ui/toast'
import { useTranslation } from 'react-i18next'
import { manager } from '.'

export type AppToasterProps = Omit<ToasterProps, 'toastManager'> &
  Partial<Pick<ToasterProps, 'toastManager'>>

export function AppToaster({
  toastManager = manager,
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
        notifications: labels?.notifications ?? (t(($) => $['toast.notifications']) || undefined),
        close: labels?.close ?? (t(($) => $['toast.close']) || undefined),
      }}
    />
  )
}
