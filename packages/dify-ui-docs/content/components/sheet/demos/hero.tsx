import { Button } from '@langgenius/dify-ui/button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import {
  Sheet,
  SheetBody,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
  SheetTrigger,
} from '@langgenius/dify-ui/sheet'

const groups = [
  {
    name: 'General',
    shortcuts: [
      { action: 'Search', keys: ['⌘', 'K'] },
      { action: 'Open settings', keys: ['⌘', ','] },
      { action: 'Toggle sidebar', keys: ['⌘', 'B'] },
    ],
  },
  {
    name: 'Editing',
    shortcuts: [
      { action: 'Undo', keys: ['⌘', 'Z'] },
      { action: 'Redo', keys: ['⌘', '⇧', 'Z'] },
      { action: 'Duplicate', keys: ['⌘', 'D'] },
      { action: 'Delete', keys: ['⌫'] },
    ],
  },
  {
    name: 'Canvas',
    shortcuts: [
      { action: 'Zoom in', keys: ['⌘', '+'] },
      { action: 'Zoom out', keys: ['⌘', '-'] },
      { action: 'Fit to screen', keys: ['⇧', '1'] },
      { action: 'Pan', keys: ['Space'] },
    ],
  },
]

export function SheetHeroDemo() {
  return (
    <Sheet>
      <SheetTrigger render={<Button />}>Keyboard shortcuts</SheetTrigger>
      <SheetContent>
        <SheetHeader>
          <SheetTitle>Keyboard shortcuts</SheetTitle>
          <SheetDescription>Available anywhere in the editor.</SheetDescription>
          <SheetHeaderCloseButton aria-label="Close" />
        </SheetHeader>
        <SheetBody className="flex flex-col gap-5">
          {groups.map((group) => (
            <section key={group.name} className="flex flex-col gap-2">
              <h3 className="system-xs-medium-uppercase text-text-tertiary">{group.name}</h3>
              <ul className="flex flex-col gap-2 system-sm-regular text-text-secondary">
                {group.shortcuts.map((shortcut) => (
                  <li key={shortcut.action} className="flex items-center justify-between gap-4">
                    {shortcut.action}
                    <KbdGroup>
                      {shortcut.keys.map((key) => (
                        <Kbd key={key}>{key}</Kbd>
                      ))}
                    </KbdGroup>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </SheetBody>
        <SheetFooter>
          <SheetClose render={<Button />}>Done</SheetClose>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}
