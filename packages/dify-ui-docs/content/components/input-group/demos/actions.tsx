import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import * as React from 'react'

const endpoint = 'https://api.dify.ai/v1'
const defaultVariableName = 'summary'

export function InputGroupActionsDemo() {
  const [copyCount, setCopyCount] = React.useState(0)
  const [variableName, setVariableName] = React.useState(defaultVariableName)
  const copied = copyCount > 0

  React.useEffect(() => {
    if (copyCount === 0) return
    const timer = window.setTimeout(() => setCopyCount(0), 2000)
    return () => window.clearTimeout(timer)
  }, [copyCount])

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(endpoint)
      setCopyCount((count) => count + 1)
    } catch {
      // Clipboard access can be denied in insecure contexts.
    }
  }

  return (
    <div className="flex w-full max-w-80 flex-col gap-4">
      <Field name="apiEndpoint">
        <FieldLabel>API endpoint</FieldLabel>
        <InputGroup>
          <InputGroupInput
            defaultValue={endpoint}
            placeholder="https://api.example.com/v1"
            readOnly
          />
          <InputGroupAddon align="inline-end">
            <Button size="small" variant="secondary" onClick={() => void handleCopy()}>
              <span className="inline-grid place-items-center">
                <span
                  aria-hidden={copied || undefined}
                  className={
                    copied ? 'invisible col-start-1 row-start-1' : 'col-start-1 row-start-1'
                  }
                >
                  Copy
                </span>
                <span
                  aria-hidden={!copied || undefined}
                  className={
                    copied
                      ? 'col-start-1 row-start-1 inline-flex items-center gap-1'
                      : 'invisible col-start-1 row-start-1 inline-flex items-center gap-1'
                  }
                >
                  <span aria-hidden="true" className="i-ri-check-line size-3.5 text-text-success" />
                  Copied
                </span>
              </span>
            </Button>
          </InputGroupAddon>
        </InputGroup>
        <span role="status" className="sr-only">
          {copied ? 'Copied API endpoint' : ''}
        </span>
      </Field>
      <Field name="variableName">
        <FieldLabel>Output variable</FieldLabel>
        <InputGroup>
          <InputGroupInput
            placeholder="answer_text"
            value={variableName}
            onValueChange={setVariableName}
            autoCapitalize="none"
            autoComplete="off"
            autoCorrect="off"
            spellCheck={false}
          />
          <InputGroupAddon align="inline-end">
            <Menu>
              <MenuTrigger
                render={
                  <IconButton
                    aria-label="Output variable actions"
                    className="active:bg-state-base-active data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
                  >
                    <span aria-hidden="true" className="i-ri-more-fill size-4" />
                  </IconButton>
                }
              />
              <MenuContent align="end">
                <MenuItem onClick={() => setVariableName('context_summary')}>
                  Use suggested name
                </MenuItem>
                <MenuItem
                  disabled={variableName === defaultVariableName}
                  onClick={() => setVariableName(defaultVariableName)}
                >
                  Reset to default
                </MenuItem>
              </MenuContent>
            </Menu>
          </InputGroupAddon>
        </InputGroup>
      </Field>
    </div>
  )
}
