import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'

export function AlertTypesDemo() {
  return (
    <div className="flex w-90 flex-col gap-3">
      <Alert type="info">
        <AlertTitle>Web app settings apply to all environments.</AlertTitle>
      </Alert>
      <Alert type="success">
        <AlertTitle>The connection is ready.</AlertTitle>
      </Alert>
      <Alert type="warning">
        <AlertTitle>This connection was updated by someone else.</AlertTitle>
      </Alert>
      <Alert type="error">
        <AlertTitle>Could not save the connection.</AlertTitle>
      </Alert>
    </div>
  )
}
