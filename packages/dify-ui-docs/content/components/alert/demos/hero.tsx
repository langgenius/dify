import { Alert, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'

export function AlertHeroDemo() {
  return (
    <Alert type="info" className="w-full max-w-90">
      <AlertTitle>Some logs in this time range may have been archived.</AlertTitle>
      <AlertDescription>Archived logs are kept for 30 days and can be exported.</AlertDescription>
    </Alert>
  )
}
