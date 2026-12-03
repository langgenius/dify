import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'

const endpoint = 'https://api.dify.ai/v1'

export function InputGroupActionsDemo() {
  return (
    <div className="flex w-80 flex-col gap-4">
      <Field name="apiEndpoint">
        <FieldLabel>API endpoint</FieldLabel>
        <InputGroup>
          <InputGroupInput value={endpoint} readOnly />
          <InputGroupAddon align="inline-end">
            <Button
              size="small"
              variant="tertiary"
              onClick={() => void navigator.clipboard.writeText(endpoint)}
            >
              Copy
            </Button>
          </InputGroupAddon>
        </InputGroup>
      </Field>
      <Field name="variableName">
        <FieldLabel>Output variable</FieldLabel>
        <InputGroup>
          <InputGroupInput defaultValue="summary" autoComplete="off" spellCheck={false} />
          <InputGroupAddon align="inline-end">
            <Menu>
              <MenuTrigger
                render={
                  <IconButton
                    aria-label="More actions"
                    className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
                  >
                    <span aria-hidden="true" className="i-ri-more-fill size-4" />
                  </IconButton>
                }
              />
              <MenuContent align="end">
                <MenuItem>Insert from context</MenuItem>
                <MenuItem>Reset to default</MenuItem>
              </MenuContent>
            </Menu>
          </InputGroupAddon>
        </InputGroup>
      </Field>
    </div>
  )
}
