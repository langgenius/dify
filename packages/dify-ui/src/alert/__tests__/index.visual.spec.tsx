import { Alert, AlertActions, AlertClose, AlertDescription, AlertTitle } from '..'
import { describeVisual } from '../../../test-utils/visual-test'
import { Button } from '../../button'

const ALERT_CASES = [
  {
    type: 'info',
    title: 'Archived logs are available for export.',
    description: 'Select a narrower date range to inspect real-time traces.',
  },
  {
    type: 'success',
    title: 'Connection verified across all regions.',
    description: 'Credentials are active and ready for workflow execution.',
  },
  {
    type: 'warning',
    title: 'Current draft will be overwritten.',
    description: 'Export the workflow as a backup before importing changes.',
  },
  {
    type: 'error',
    title: 'Could not save the connection.',
    description: 'Authentication failed with the configured endpoint.',
  },
] as const

describeVisual('alert', {
  types: {
    width: 520,
    render: () => (
      <div className="flex flex-col gap-3">
        {ALERT_CASES.map(({ type, title, description }) => (
          <Alert key={type} type={type}>
            <AlertTitle>{title}</AlertTitle>
            <AlertDescription>{description}</AlertDescription>
            <AlertActions>
              <Button size="small" variant="primary">
                Confirm
              </Button>
              <Button size="small">Details</Button>
            </AlertActions>
            <AlertClose aria-label={`Dismiss ${type} alert`} />
          </Alert>
        ))}
      </div>
    ),
  },
})
