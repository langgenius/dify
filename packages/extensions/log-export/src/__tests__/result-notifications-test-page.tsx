import InSiteMessageNotification from '@dify-ext/cloud-ops/in-site-message/notification'
import {
  AppToaster,
  createAppDetailFixture,
  ConversationLogs as Logs,
  MAIN_CONTENT_ID,
  SkipLink,
} from '@dify/web-sdk/testing'
import {
  logExportFixtureAppId as appId,
  commonEnMessages as common,
} from '@dify/web-sdk/testing-browser'
import { useState } from 'react'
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
