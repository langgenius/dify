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
  // Without a connection the text that explains it can no longer be loaded, so it is loaded up
  // front, without holding back the page.
  useTranslation(['requestErrors'], { useSuspense: false })

  return (
    <Toaster
      {...props}
      toastManager={toastManager}
      timeout={timeout}
      limit={limit}
      labels={{
        notifications: labels?.notifications ?? t(($) => $['toast.notifications']),
        close: labels?.close ?? t(($) => $['toast.close']),
      }}
    />
  )
}
