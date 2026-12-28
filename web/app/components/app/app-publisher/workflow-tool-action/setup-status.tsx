import { Badge } from '@langgenius/dify-ui/badge'

type WorkflowToolSetupStatusProps = {
  label: string
}

const WorkflowToolSetupStatus = ({ label }: WorkflowToolSetupStatusProps) => {
  return (
    <Badge role="status" aria-label={label} size="xs">
      {label}
    </Badge>
  )
}

export default WorkflowToolSetupStatus
