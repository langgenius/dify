import { Button } from '@langgenius/dify-ui/button'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
  SheetTrigger,
} from '@langgenius/dify-ui/sheet'
import * as React from 'react'

type Color = {
  name: string
  hex: string
  rgb: string
  hsl: string
}

const colors: Color[] = [
  { name: 'Coral', hex: '#FF7F50', rgb: '255, 127, 80', hsl: '16°, 100%, 66%' },
  { name: 'Teal', hex: '#008080', rgb: '0, 128, 128', hsl: '180°, 100%, 25%' },
  { name: 'Gold', hex: '#FFD700', rgb: '255, 215, 0', hsl: '51°, 100%, 50%' },
  { name: 'Indigo', hex: '#4B0082', rgb: '75, 0, 130', hsl: '275°, 100%, 25%' },
]

export function SheetSwitchItemsDemo() {
  return (
    <Sheet<Color> modal={false} disablePointerDismissal>
      {({ payload }) => (
        <React.Fragment>
          <div className="flex w-full max-w-40 flex-col gap-2">
            {colors.map((color) => (
              <SheetTrigger<Color>
                key={color.name}
                payload={color}
                render={<Button className="justify-start" />}
              >
                <span
                  aria-hidden="true"
                  className="size-3 shrink-0 rounded-full"
                  style={{ backgroundColor: color.hex }}
                />
                {color.name}
              </SheetTrigger>
            ))}
          </div>
          <SheetContent side="start">
            <SheetHeader>
              <SheetTitle>{payload?.name}</SheetTitle>
              <SheetDescription>{payload?.hex}</SheetDescription>
              <SheetHeaderCloseButton aria-label="Close" />
            </SheetHeader>
            <SheetBody className="flex flex-col gap-4">
              <div
                aria-hidden="true"
                className="h-24 shrink-0 rounded-lg"
                style={{ backgroundColor: payload?.hex }}
              />
              <dl className="flex flex-col gap-3 system-sm-regular">
                <div className="flex justify-between gap-4">
                  <dt className="text-text-tertiary">HEX</dt>
                  <dd className="font-mono text-text-primary">{payload?.hex}</dd>
                </div>
                <div className="flex justify-between gap-4">
                  <dt className="text-text-tertiary">RGB</dt>
                  <dd className="font-mono text-text-primary">{payload?.rgb}</dd>
                </div>
                <div className="flex justify-between gap-4">
                  <dt className="text-text-tertiary">HSL</dt>
                  <dd className="font-mono text-text-primary">{payload?.hsl}</dd>
                </div>
              </dl>
            </SheetBody>
          </SheetContent>
        </React.Fragment>
      )}
    </Sheet>
  )
}
