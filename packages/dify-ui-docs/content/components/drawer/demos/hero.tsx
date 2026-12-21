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

const details = [
  { label: 'App mode', value: 'Chatflow' },
  { label: 'Temperature', value: '0.7', tabular: true },
  { label: 'Knowledge bases', value: 'Product docs, Refund policy' },
  { label: 'Service endpoint', value: '/v1/chat-messages', mono: true },
  { label: 'Rate limit', value: '60 requests / min', tabular: true },
  { label: 'Memory window', value: '12 messages', tabular: true },
]

export function DrawerHeroDemo() {
  return (
    <Drawer swipeDirection="right">
      <DrawerTrigger render={<Button />}>App details</DrawerTrigger>
      <DrawerPortal>
        <DrawerBackdrop />
        <DrawerViewport>
          <DrawerPopup>
            <div className="flex shrink-0 items-start gap-4 px-6 pt-6 pb-4">
              <div className="flex min-w-0 flex-1 flex-col gap-1">
                <DrawerTitle className="title-xl-semi-bold text-text-primary">
                  Customer support bot
                </DrawerTitle>
                <DrawerDescription className="system-sm-regular text-text-tertiary">
                  Published configuration for the active production release.
                </DrawerDescription>
              </div>
              <DrawerClose
                render={
                  <IconButton aria-label="Close drawer" size="lg">
                    <span aria-hidden="true" className="i-ri-close-line size-4" />
                  </IconButton>
                }
              />
            </div>
            <DrawerContent className="px-6 pt-2 pb-6">
              <dl className="divide-y divide-divider-subtle">
                {details.map((item) => (
                  <div
                    key={item.label}
                    className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-3 first:pt-0"
                  >
                    <dt className="system-xs-medium text-text-tertiary">{item.label}</dt>
                    <dd
                      className={`system-sm-medium text-text-primary ${item.mono ? 'font-mono' : ''} ${item.tabular ? 'tabular-nums' : ''}`}
                    >
                      {item.value}
                    </dd>
                  </div>
                ))}
              </dl>
            </DrawerContent>
            <div className="flex shrink-0 justify-end border-t-[0.5px] border-divider-subtle px-6 py-4">
              <DrawerClose render={<Button />}>Close</DrawerClose>
            </div>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}
