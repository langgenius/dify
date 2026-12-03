import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'

export function InputValidationDemo() {
  return (
    <Form aria-label="Webhook settings" className="grid w-80 gap-4" onFormSubmit={() => {}}>
      <Field name="webhookUrl">
        <FieldLabel>Webhook URL</FieldLabel>
        <Input
          type="url"
          required
          autoComplete="off"
          placeholder="https://example.com/hooks/dify"
          spellCheck={false}
        />
        <FieldDescription>Receives a POST request when a workflow run finishes.</FieldDescription>
        <FieldError match="valueMissing">Webhook URL is required.</FieldError>
        <FieldError match="typeMismatch">Enter a full URL including https://.</FieldError>
      </Field>
      <Field name="notifyEmail">
        <FieldLabel>Notification email</FieldLabel>
        <Input type="email" autoComplete="email" spellCheck={false} />
        <FieldError match="typeMismatch">Enter a valid email address.</FieldError>
      </Field>
      <div className="flex justify-end">
        <Button type="submit" variant="primary">
          Save
        </Button>
      </div>
    </Form>
  )
}
