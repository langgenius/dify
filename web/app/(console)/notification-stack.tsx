'use client'

import InSiteMessageNotification from '@/app/components/app/in-site-message/notification'
import LogExportNotifications from '@/features/log-export/result-notifications'

export default function ConsoleNotificationStack() {
  return (
    <div className="pointer-events-none fixed inset-e-0 bottom-0 z-50 flex max-h-dvh w-102 max-w-full flex-col gap-2 overflow-y-auto overscroll-contain p-6">
      <LogExportNotifications />
      <InSiteMessageNotification />
    </div>
  )
}
