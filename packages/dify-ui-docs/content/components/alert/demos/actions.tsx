import { Alert, AlertActions, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'

export function AlertActionsDemo() {
  return (
    <Alert type="warning" className="w-full max-w-90">
      <AlertTitle>Knowledge base index is out of date.</AlertTitle>
      <AlertDescription>
        Three documents changed since the last sync. Re-index to include the latest edits in
        retrieval.
      </AlertDescription>
      <AlertActions>
        <Button size="small" variant="primary">
          Re-index now
        </Button>
        <Button size="small">View changes</Button>
      </AlertActions>
    </Alert>
  )
}
