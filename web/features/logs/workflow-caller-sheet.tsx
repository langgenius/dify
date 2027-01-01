import type { inferParserType } from 'nuqs'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useQueryStates } from 'nuqs'
import { lazy, Suspense, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { validate as isUuid } from 'uuid'
import { CallLogLoading } from '@/app/components/workflow/run/subagent-calls/load-state'
import { workflowCallParsers } from './agent-log-location'

const RecordedExchange = lazy(async () => ({
  default: (await import('./recorded-call')).RecordedExchange,
}))

// A log reader can inspect this exchange without access to the entire run.
export function WorkflowCallerSheet({ appId }: { appId: string }) {
  const [location, setLocation] = useQueryStates(workflowCallParsers)
  // Keep the exchange visible while the sheet slides out after clearing its URL.
  const [closing, setClosing] = useState<typeof location>()
  const open = location.call_id !== null
  return (
    <Sheet
      open={open}
      onOpenChange={(open) => {
        if (!open) {
          setClosing(location)
          void setLocation(null)
        }
      }}
      onOpenChangeComplete={(open) => {
        if (!open) setClosing(undefined)
      }}
    >
      <Suspense fallback={null}>
        <SheetContent className="w-150">
          <CallerExchange appId={appId} location={open ? location : (closing ?? location)} />
        </SheetContent>
      </Suspense>
    </Sheet>
  )
}

function CallerExchange({
  appId,
  location,
}: {
  appId: string
  location: inferParserType<typeof workflowCallParsers>
}) {
  const { t } = useTranslation(['agentV2', 'common'])
  const { workflow_run_id, node_execution_id, call_id } = location
  return (
    <>
      <SheetHeader>
        <SheetTitle>{t(($) => $['subagentCalls.title'])}</SheetTitle>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <SheetBody>
        {workflow_run_id &&
        node_execution_id &&
        call_id &&
        isUuid(workflow_run_id) &&
        isUuid(node_execution_id) &&
        isUuid(call_id) ? (
          <Suspense fallback={<CallLogLoading />}>
            <RecordedExchange
              source={{
                kind: 'workflow',
                params: { app_id: appId, workflow_run_id, node_execution_id },
              }}
              callId={call_id}
            />
          </Suspense>
        ) : (
          t(($) => $['agentDetail.logs.empty'])
        )}
      </SheetBody>
    </>
  )
}
