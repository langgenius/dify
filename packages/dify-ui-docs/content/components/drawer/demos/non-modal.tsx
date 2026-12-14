import { Button } from '@langgenius/dify-ui/button'
import {
  Drawer,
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

const tools = [
  { name: 'search_web', description: 'Searches the web and returns the top results.' },
  { name: 'fetch_page', description: 'Reads the text content of a public URL.' },
  { name: 'summarize', description: 'Condenses a long passage into key points.' },
]

export function DrawerNonModalDemo() {
  return (
    <Drawer swipeDirection="right" modal={false} disablePointerDismissal>
      <DrawerTrigger render={<Button />}>Tool details</DrawerTrigger>
      <DrawerPortal>
        <DrawerViewport className="pointer-events-none">
          <DrawerPopup className="pointer-events-auto data-ending-style:shadow-none data-starting-style:shadow-none data-[swipe-direction=right]:top-2 data-[swipe-direction=right]:right-2 data-[swipe-direction=right]:bottom-2 data-[swipe-direction=right]:h-auto data-[swipe-direction=right]:w-100 data-[swipe-direction=right]:rounded-2xl data-ending-style:data-[swipe-direction=right]:transform-[translateX(calc(100%+1rem))] data-starting-style:data-[swipe-direction=right]:transform-[translateX(calc(100%+1rem))]">
            <div className="flex shrink-0 items-start gap-4 px-6 pt-6 pb-4">
              <div className="flex min-w-0 flex-1 flex-col gap-1">
                <DrawerTitle className="title-xl-semi-bold text-text-primary">
                  Web Research
                </DrawerTitle>
                <DrawerDescription className="system-sm-regular text-text-tertiary">
                  3 tools available to agents in this workspace.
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
              <ul className="flex flex-col gap-2">
                {tools.map((tool) => (
                  <li key={tool.name} className="rounded-xl bg-background-section-burn px-3 py-2.5">
                    <p className="font-mono system-sm-medium text-text-primary">{tool.name}</p>
                    <p className="mt-0.5 system-xs-regular text-text-tertiary">
                      {tool.description}
                    </p>
                  </li>
                ))}
              </ul>
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}
