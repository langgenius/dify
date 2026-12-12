import { useState } from 'react'
import InSiteMessageNotification from '@/app/components/app/in-site-message/notification'
import Logs from '@/app/components/app/log'
import { appId } from '@/app/components/app/log/__tests__/log-export-fixtures'
import { MAIN_CONTENT_ID, SkipLink } from '@/app/components/main-nav/skip-link'
import { AppToaster } from '@/app/notifications/app-toaster'
import common from '@/i18n/locales/en-US/common.json'
import { createAppDetailFixture } from '@/test/fixtures/app'
import LogExportNotifications from '../result-notifications'

export function ConsolePage({ withLogs }: { withLogs: boolean }) {
  const [logs, setLogs] = useState(withLogs)
  return (
    <div className="flex h-dvh flex-col bg-background-body">
      <AppToaster timeout={5000} limit={3} />
      <SkipLink>{common['navigation.skipToMain']}</SkipLink>
      {logs ? (
        <>
          <button type="button" onClick={() => setLogs(false)}>
            Workspace
          </button>
          <Logs
            appDetail={createAppDetailFixture({
              id: appId,
              mode: 'chat',
              name: 'Support Assistant',
            })}
          />
        </>
      ) : (
        <main id={MAIN_CONTENT_ID} className="p-8">
          <h1 className="title-2xl-semi-bold text-text-primary">Workspace</h1>
          <button type="button">Workspace control</button>
        </main>
      )}
      <InSiteMessageNotification />
      <LogExportNotifications />
    </div>
  )
}
