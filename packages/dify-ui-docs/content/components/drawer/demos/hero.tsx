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

const settings = [
  { label: 'Model', value: 'gpt-4.1' },
  { label: 'Temperature', value: '0.7' },
  { label: 'Max tokens', value: '4,096' },
  { label: 'Response format', value: 'Streaming text' },
]

export function DrawerHeroDemo() {
  return (
    <Drawer swipeDirection="right">
      <DrawerTrigger render={<Button />}>Model settings</DrawerTrigger>
      <DrawerPortal>
        <DrawerBackdrop />
        <DrawerViewport>
          <DrawerPopup>
            <DrawerContent>
              <div className="flex shrink-0 items-start gap-4 px-6 pt-6 pb-4">
                <div className="flex min-w-0 flex-1 flex-col gap-1">
                  <DrawerTitle className="title-xl-semi-bold text-text-primary">
                    Model settings
                  </DrawerTitle>
                  <DrawerDescription className="system-sm-regular text-text-tertiary">
                    Applies to every conversation in Customer Support Bot.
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
              <dl className="flex flex-1 flex-col gap-3 px-6 pb-6">
                {settings.map((setting) => (
                  <div
                    key={setting.label}
                    className="rounded-xl bg-background-section-burn px-3 py-2"
                  >
                    <dt className="system-xs-medium text-text-tertiary">{setting.label}</dt>
                    <dd className="system-sm-medium text-text-secondary">{setting.value}</dd>
                  </div>
                ))}
              </dl>
              <div className="flex shrink-0 justify-end gap-2 border-t-[0.5px] border-divider-subtle px-6 py-4">
                <DrawerClose render={<Button />}>Cancel</DrawerClose>
                <DrawerClose render={<Button variant="primary" />}>Save</DrawerClose>
              </div>
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}
