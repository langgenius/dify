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

type Run = {
  id: string
  startedAt: string
  status: string
  tokens: string
}

const runs: Run[] = [
  { id: '8f2c', startedAt: 'Today, 09:41', status: 'Succeeded', tokens: '1,284' },
  { id: '7a19', startedAt: 'Today, 09:12', status: 'Failed', tokens: '312' },
  { id: '6d03', startedAt: 'Yesterday, 18:05', status: 'Succeeded', tokens: '2,047' },
]

export function DrawerPayloadDemo() {
  return (
    <Drawer<Run> swipeDirection="right">
      {({ payload }) => (
        <>
          <ul className="flex flex-col gap-2">
            {runs.map((run) => (
              <li
                key={run.id}
                className="flex items-center gap-3 system-sm-regular text-text-secondary"
              >
                <span className="w-36">{run.startedAt}</span>
                <span className="w-20">{run.status}</span>
                <DrawerTrigger<Run>
                  payload={run}
                  aria-label={`View run ${run.id}`}
                  render={<Button size="small" />}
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
                <DrawerContent>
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
                  <dl className="grid grid-cols-2 gap-3 px-6 pb-6">
                    <div className="rounded-xl bg-background-section-burn px-3 py-2">
                      <dt className="system-xs-medium text-text-tertiary">Status</dt>
                      <dd className="system-sm-medium text-text-secondary">{payload?.status}</dd>
                    </div>
                    <div className="rounded-xl bg-background-section-burn px-3 py-2">
                      <dt className="system-xs-medium text-text-tertiary">Tokens</dt>
                      <dd className="system-sm-medium text-text-secondary">{payload?.tokens}</dd>
                    </div>
                  </dl>
                </DrawerContent>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </>
      )}
    </Drawer>
  )
}
