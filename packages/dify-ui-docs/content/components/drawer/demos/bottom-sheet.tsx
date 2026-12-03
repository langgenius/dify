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
            <DrawerContent className="mx-auto w-full max-w-lg px-6 pt-4 pb-6">
              <DrawerTitle className="title-xl-semi-bold text-text-primary">
                Publish Customer Support Bot
              </DrawerTitle>
              <DrawerDescription className="mt-1 system-sm-regular text-text-tertiary">
                Choose where people reach the published version.
              </DrawerDescription>
              <div className="mt-4 flex flex-col gap-2">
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
