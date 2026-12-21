'use client'

import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useQueryStates } from 'nuqs'
import { useTranslation } from 'react-i18next'
import { validate as isUuid } from 'uuid'
import { workflowCallParsers } from './agent-log-location'
import { RecordedExchange } from './recorded-call'

// A log reader can inspect this exchange without access to the entire run.
export function WorkflowCallerSheet({ appId }: { appId: string }) {
  const { t } = useTranslation(['agentV2', 'common'])
  const [location, setLocation] = useQueryStates(workflowCallParsers)
  const { workflow_run_id, node_execution_id, call_id } = location
  return (
    <Sheet
      open={call_id !== null}
      onOpenChange={(open) => {
        if (!open) void setLocation(null)
      }}
    >
      <SheetContent className="w-150">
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
            <RecordedExchange
              source={{
                kind: 'workflow',
                params: { app_id: appId, workflow_run_id, node_execution_id },
              }}
              callId={call_id}
            />
          ) : (
            t(($) => $['agentDetail.logs.empty'])
          )}
        </SheetBody>
      </SheetContent>
    </Sheet>
  )
}
