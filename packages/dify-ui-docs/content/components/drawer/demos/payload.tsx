import { Button } from '@langgenius/dify-ui/button'
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import * as React from 'react'

type Run = {
  id: string
  startedAt: string
  status: 'Succeeded' | 'Failed'
  duration: string
  tokens: string
}

const runs: Run[] = [
  { id: '8f2c', startedAt: 'Today, 09:41', status: 'Succeeded', duration: '2.4s', tokens: '1,284' },
  { id: '7a19', startedAt: 'Today, 09:12', status: 'Failed', duration: '0.8s', tokens: '312' },
  {
    id: '6d03',
    startedAt: 'Yesterday, 18:05',
    status: 'Succeeded',
    duration: '3.1s',
    tokens: '2,047',
  },
]

function RunStatus({ status }: { status: Run['status'] }) {
  return (
    <span className="flex shrink-0 items-center gap-1.5 system-xs-medium text-text-secondary">
      <StatusDot status={status === 'Succeeded' ? 'success' : 'error'} size="small" />
      {status}
    </span>
  )
}

export function DrawerPayloadDemo() {
  return (
    <Drawer<Run> swipeDirection="right">
      {({ payload }) => (
        <React.Fragment>
          <ul className="flex w-full max-w-md flex-col divide-y divide-divider-subtle">
            {runs.map((run) => (
              <li key={run.id} className="flex items-center gap-3 py-2.5">
                <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="truncate system-sm-medium text-text-primary">Run {run.id}</span>
                  <span className="truncate system-xs-regular text-text-tertiary">
                    {run.startedAt}
                  </span>
                </div>
                <RunStatus status={run.status} />
                <DrawerTrigger<Run>
                  payload={run}
                  aria-label={`View run ${run.id}`}
                  render={<Button size="small" className="shrink-0" />}
                >
                  View
                </DrawerTrigger>
              </li>
            ))}
          </ul>
          <DrawerPortal>
            <DrawerBackdrop />
            <DrawerViewport>
              <DrawerPopup>
                <div className="flex shrink-0 items-start gap-4 px-6 pt-6 pb-4">
                  <div className="flex min-w-0 flex-1 flex-col gap-1">
                    <DrawerTitle className="title-xl-semi-bold text-text-primary">
                      Run {payload?.id}
                    </DrawerTitle>
                    <DrawerDescription className="system-sm-regular text-text-tertiary">
                      Started {payload?.startedAt}
                    </DrawerDescription>
                  </div>
                  <DrawerClose
                    render={
                      <IconButton aria-label="Close" size="lg">
                        <span aria-hidden="true" className="i-ri-close-line size-4" />
                      </IconButton>
                    }
                  />
                </div>
                <DrawerContent className="px-6 pb-6">
                  {payload && (
                    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                      <div className="col-span-2 flex min-w-0 flex-col gap-1 rounded-xl bg-background-section-burn px-3 py-2.5 sm:col-span-1">
                        <dt className="system-xs-medium text-text-tertiary">Status</dt>
                        <dd>
                          <RunStatus status={payload.status} />
                        </dd>
                      </div>
                      <div className="flex min-w-0 flex-col gap-1 rounded-xl bg-background-section-burn px-3 py-2.5">
                        <dt className="system-xs-medium text-text-tertiary">Duration</dt>
                        <dd className="system-sm-medium text-text-primary tabular-nums">
                          {payload.duration}
                        </dd>
                      </div>
                      <div className="flex min-w-0 flex-col gap-1 rounded-xl bg-background-section-burn px-3 py-2.5">
                        <dt className="system-xs-medium text-text-tertiary">Tokens</dt>
                        <dd className="system-sm-medium text-text-primary tabular-nums">
                          {payload.tokens}
                        </dd>
                      </div>
                    </dl>
                  )}
                </DrawerContent>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </React.Fragment>
      )}
    </Drawer>
  )
}
