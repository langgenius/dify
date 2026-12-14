import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'

export function AlertTypesDemo() {
  return (
    <div className="flex w-full max-w-90 flex-col gap-3">
      <Alert type="info">
        <AlertTitle>Changes to this connection apply to every app that uses it.</AlertTitle>
      </Alert>
      <Alert type="success">
        <AlertTitle>The connection is ready.</AlertTitle>
      </Alert>
      <Alert type="warning">
        <AlertTitle>This connection was updated by someone else.</AlertTitle>
      </Alert>
      <Alert type="error" role="note">
        <AlertTitle>The last sync of this connection failed.</AlertTitle>
      </Alert>
    </div>
  )
}
