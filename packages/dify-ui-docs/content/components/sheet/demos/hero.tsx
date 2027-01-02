import { Button } from '@langgenius/dify-ui/button'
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

const notifications = [
  { title: 'Export finished', detail: 'quarterly-summary.csv is ready to download.', time: '2m' },
  { title: 'New comment', detail: 'Mina replied to your note on the intro section.', time: '18m' },
  { title: 'Storage almost full', detail: 'You have used 92% of your space.', time: '1h' },
  { title: 'Invitation accepted', detail: 'Leo joined the Design workspace.', time: '3h' },
  { title: 'Backup completed', detail: 'All 1,240 files were backed up.', time: 'Yesterday' },
  {
    title: 'Password changed',
    detail: 'Your password was updated from a new device.',
    time: 'Mon',
  },
]

export function SheetHeroDemo() {
  return (
    <Sheet>
      <SheetTrigger render={<Button />}>Notifications</SheetTrigger>
      <SheetContent>
        <SheetHeader>
          <SheetTitle>Notifications</SheetTitle>
          <SheetDescription>6 updates from the past week.</SheetDescription>
          <SheetHeaderCloseButton aria-label="Close" />
        </SheetHeader>
        <SheetBody>
          <ul className="flex flex-col divide-y divide-divider-subtle">
            {notifications.map((notification) => (
              <li key={notification.title} className="flex gap-3 py-3">
                <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <p className="system-sm-medium text-text-primary">{notification.title}</p>
                  <p className="system-xs-regular text-text-tertiary">{notification.detail}</p>
                </div>
                <span className="shrink-0 system-xs-regular text-text-quaternary">
                  {notification.time}
                </span>
              </li>
            ))}
          </ul>
        </SheetBody>
        <SheetFooter>
          <SheetClose render={<Button />}>Done</SheetClose>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}
