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
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
} from '@langgenius/dify-ui/number-field'
import { Switch } from '@langgenius/dify-ui/switch'

export function DrawerHeroDemo() {
  return (
    <Drawer swipeDirection="right">
      <DrawerTrigger render={<Button />}>
        <span aria-hidden="true" className="i-ri-equalizer-2-line size-4" />
        Model settings
      </DrawerTrigger>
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
              <div className="flex flex-1 flex-col gap-5 px-6 pt-2 pb-6">
                <Field name="temperature">
                  <FieldLabel>Temperature</FieldLabel>
                  <NumberField defaultValue={0.7} min={0} max={2} step={0.1}>
                    <NumberFieldGroup>
                      <NumberFieldInput />
                      <NumberFieldControls>
                        <NumberFieldIncrement />
                        <NumberFieldDecrement />
                      </NumberFieldControls>
                    </NumberFieldGroup>
                  </NumberField>
                  <FieldDescription>Higher values make answers more varied.</FieldDescription>
                </Field>
                <Field name="maxTokens">
                  <FieldLabel>Max tokens</FieldLabel>
                  <NumberField defaultValue={4096} min={1} max={32768} step={256}>
                    <NumberFieldGroup>
                      <NumberFieldInput />
                      <NumberFieldControls>
                        <NumberFieldIncrement />
                        <NumberFieldDecrement />
                      </NumberFieldControls>
                    </NumberFieldGroup>
                  </NumberField>
                  <FieldDescription>Caps the length of each response.</FieldDescription>
                </Field>
                <Field name="streaming">
                  <FieldLabel className="flex w-full items-center justify-between gap-3">
                    Stream responses
                    <Switch defaultChecked />
                  </FieldLabel>
                  <FieldDescription>Show the answer as it is generated.</FieldDescription>
                </Field>
              </div>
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
