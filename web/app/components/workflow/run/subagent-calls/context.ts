import { createContext } from 'react'

export type WorkflowLogRun = {
  appId: string
  workflowRunId: string
}

export const WorkflowSubagentCallsContext = createContext<
  (WorkflowLogRun & { nodeExecutionIds: ReadonlySet<string> }) | null
>(null)
