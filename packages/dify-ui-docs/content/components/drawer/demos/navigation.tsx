import { Button } from '@langgenius/dify-ui/button'
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import * as React from 'react'

const links = [
  { icon: 'i-ri-apps-2-line', label: 'Studio', href: 'https://example.com/studio', current: true },
  { icon: 'i-ri-book-open-line', label: 'Knowledge', href: 'https://example.com/knowledge' },
  { icon: 'i-ri-hammer-line', label: 'Tools', href: 'https://example.com/tools' },
  { icon: 'i-ri-compass-3-line', label: 'Explore', href: 'https://example.com/explore' },
]

export function DrawerNavigationDemo() {
  const [open, setOpen] = React.useState(false)

  return (
    <Drawer swipeDirection="left" open={open} onOpenChange={setOpen}>
      <DrawerTrigger render={<Button />}>
        <span aria-hidden="true" className="i-ri-menu-line size-4" />
        Menu
      </DrawerTrigger>
      <DrawerPortal>
        <DrawerBackdrop />
        <DrawerViewport>
          <DrawerPopup className="data-[swipe-direction=left]:w-72">
            <div className="flex shrink-0 items-center justify-between gap-4 ps-5 pe-3 pt-3 pb-2">
              <DrawerTitle className="title-xl-semi-bold text-text-primary">Menu</DrawerTitle>
              <DrawerClose
                render={
                  <IconButton aria-label="Close menu" size="lg">
                    <span aria-hidden="true" className="i-ri-close-line size-4" />
                  </IconButton>
                }
              />
            </div>
            <DrawerContent className="px-3 pb-4">
              <nav aria-label="Main">
                <ul className="flex flex-col gap-0.5">
                  {links.map((link) => (
                    <li key={link.label}>
                      <a
                        href={link.href}
                        aria-current={link.current ? 'page' : undefined}
                        className="flex h-10 items-center gap-2.5 rounded-lg px-2 system-sm-medium text-text-secondary outline-state-accent-solid hover:bg-state-base-hover focus-visible:outline-2 active:bg-state-base-active aria-[current=page]:bg-state-accent-active aria-[current=page]:text-text-accent"
                        onClick={(event) => {
                          event.preventDefault()
                          setOpen(false)
                        }}
                      >
                        <span aria-hidden="true" className={`${link.icon} size-4`} />
                        {link.label}
                      </a>
                    </li>
                  ))}
                </ul>
              </nav>
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}
