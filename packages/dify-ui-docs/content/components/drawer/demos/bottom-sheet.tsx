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

const channels = [
  { icon: 'i-ri-global-line', label: 'Public web app' },
  { icon: 'i-ri-code-s-slash-line', label: 'Embed on a website' },
  { icon: 'i-ri-terminal-box-line', label: 'Backend service API' },
]

export function DrawerBottomSheetDemo() {
  return (
    <Drawer>
      <DrawerTrigger render={<Button />}>Publish app</DrawerTrigger>
      <DrawerPortal>
        <DrawerBackdrop />
        <DrawerViewport>
          <DrawerPopup>
            <div
              aria-hidden="true"
              className="mx-auto mt-3 h-1 w-10 shrink-0 rounded-full bg-state-base-handle"
            />
            <div className="mx-auto flex w-full max-w-lg shrink-0 items-start gap-4 px-6 pt-4 pb-3">
              <div className="flex min-w-0 flex-1 flex-col gap-1">
                <DrawerTitle className="title-xl-semi-bold text-text-primary">
                  Publish Customer support bot
                </DrawerTitle>
                <DrawerDescription className="system-sm-regular text-text-tertiary">
                  Choose where people reach the published version.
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
            <DrawerContent className="mx-auto w-full max-w-lg px-6 pt-1 pb-6">
              <div className="flex flex-col gap-2">
                {channels.map((channel) => (
                  <DrawerClose key={channel.label} render={<Button className="justify-start" />}>
                    <span aria-hidden="true" className={`${channel.icon} size-4`} />
                    {channel.label}
                  </DrawerClose>
                ))}
              </div>
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}
