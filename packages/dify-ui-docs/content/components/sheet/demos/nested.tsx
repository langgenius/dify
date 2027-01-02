import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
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

export function SheetNestedDemo() {
  return (
    <Sheet>
      <SheetTrigger render={<Button />}>View order</SheetTrigger>
      <SheetContent className="w-100">
        <SheetHeader>
          <SheetTitle>Order 1042</SheetTitle>
          <SheetDescription>3 items, placed on Monday.</SheetDescription>
          <SheetHeaderCloseButton aria-label="Close order" />
        </SheetHeader>
        <SheetBody>
          <ul className="flex flex-col divide-y divide-divider-subtle system-sm-regular text-text-secondary">
            <li className="py-3">Desk lamp</li>
            <li className="py-3">Notebook, pack of 3</li>
            <li className="py-3">Fountain pen</li>
          </ul>
        </SheetBody>
        <SheetFooter>
          <Sheet>
            <SheetTrigger render={<Button />}>View shipment</SheetTrigger>
            <SheetContent className="w-140">
              <SheetHeader>
                <SheetTitle>Shipment</SheetTitle>
                <SheetDescription>Arrives on Thursday.</SheetDescription>
                <SheetHeaderCloseButton aria-label="Close shipment" />
              </SheetHeader>
              <SheetBody>
                <ul className="flex flex-col divide-y divide-divider-subtle system-sm-regular text-text-secondary">
                  <li className="py-3">Packed on Tuesday</li>
                  <li className="py-3">Left the warehouse on Wednesday</li>
                </ul>
              </SheetBody>
              <SheetFooter>
                <Dialog>
                  <DialogTrigger render={<Button />}>Package details</DialogTrigger>
                  <DialogContent>
                    <DialogHeader>
                      <DialogTitle>Package details</DialogTitle>
                      <DialogHeaderCloseButton aria-label="Close package details" />
                    </DialogHeader>
                    <DialogBody>
                      <p className="system-sm-regular text-text-secondary">
                        One box, 40 × 30 × 20 cm, 2.4 kg.
                      </p>
                    </DialogBody>
                    <DialogFooter>
                      <DialogClose render={<Button />}>Done</DialogClose>
                    </DialogFooter>
                  </DialogContent>
                </Dialog>
                <Sheet>
                  <SheetTrigger render={<Button />}>Delivery address</SheetTrigger>
                  <SheetContent className="w-110">
                    <SheetHeader>
                      <SheetTitle>Delivery address</SheetTitle>
                      <SheetHeaderCloseButton aria-label="Close delivery address" />
                    </SheetHeader>
                    <SheetBody>
                      <p className="system-sm-regular text-text-secondary">
                        12 Garden Street, second floor. Leave the parcel at the front desk.
                      </p>
                    </SheetBody>
                    <SheetFooter>
                      <SheetClose render={<Button />}>Done</SheetClose>
                    </SheetFooter>
                  </SheetContent>
                </Sheet>
              </SheetFooter>
            </SheetContent>
          </Sheet>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}
