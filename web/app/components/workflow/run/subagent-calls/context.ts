import type { ReactNode } from 'react'
import type { NodeTracing } from '@/types/workflow'
import { createContext } from 'react'

export type WorkflowLogRun = {
  appId: string
  workflowRunId: string
}

export const WorkflowSubagentCallsContext = createContext<
  | (WorkflowLogRun & { kind: 'workflow'; nodeExecutionIds: ReadonlySet<string> })
  | { kind: 'draft'; appId: string }
  | { kind: 'preview'; executions: ReadonlyMap<string, NodeTracing> }
  | null
>(null)

export const CallPanelTargetContext = createContext<HTMLDivElement | null>(null)

export const CallPanelFallbackContext = createContext<ReactNode>(null)
