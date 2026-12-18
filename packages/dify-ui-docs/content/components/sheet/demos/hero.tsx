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

const details = [
  { name: 'Type', value: 'PDF document' },
  { name: 'Size', value: '2.4 MB' },
  { name: 'Pages', value: '18' },
  { name: 'Created', value: 'March 4, 2026' },
  { name: 'Modified', value: 'Yesterday' },
]

export function SheetHeroDemo() {
  return (
    <Sheet>
      <SheetTrigger render={<Button />}>File details</SheetTrigger>
      <SheetContent>
        <SheetHeader>
          <SheetTitle>annual-report.pdf</SheetTitle>
          <SheetDescription>Shared with 3 people.</SheetDescription>
          <SheetHeaderCloseButton aria-label="Close" />
        </SheetHeader>
        <SheetBody>
          <dl className="flex flex-col gap-3 system-sm-regular">
            {details.map((detail) => (
              <div key={detail.name} className="flex justify-between gap-4">
                <dt className="text-text-tertiary">{detail.name}</dt>
                <dd className="text-text-primary">{detail.value}</dd>
              </div>
            ))}
          </dl>
        </SheetBody>
        <SheetFooter>
          <SheetClose render={<Button />}>Close</SheetClose>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}
