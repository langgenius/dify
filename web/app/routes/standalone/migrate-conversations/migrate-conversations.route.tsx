import { ParamBoundary } from '../../helpers'
import MigrateConversationsContent from './content'

export function Component() {
  return (
    <ParamBoundary>
      <MigrateConversationsContent />
    </ParamBoundary>
  )
}
