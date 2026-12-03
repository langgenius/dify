import { Alert, AlertActions, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'

export function AlertActionsDemo() {
  return (
    <Alert type="warning" className="w-90">
      <AlertTitle>Current draft will be overwritten.</AlertTitle>
      <AlertDescription>Export the workflow as a backup before importing.</AlertDescription>
      <AlertActions>
        <Button size="small" variant="primary">
          Back up current draft
        </Button>
        <Button size="small">Import anyway</Button>
      </AlertActions>
    </Alert>
  )
}
