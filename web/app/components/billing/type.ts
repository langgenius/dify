type DocumentProcessingPriority = 'standard' | 'priority' | 'top-priority'
type WorkflowExecutionSpeed = 'standard' | 'faster' | 'priority'

type PlanQuota = {
  count: number
  perMonth: boolean
}

export type PlanInfo = {
  level: number
  price: number
  messageRequest: PlanQuota
  appRuns: number | 'unlimited'
  teamMembers: number
  buildApps: number
  documents: number
  vectorSpace: string
  documentsRequestQuota: number
  documentProcessingPriority: DocumentProcessingPriority
  triggerEvents: PlanQuota | 'unlimited'
  workflowExecution: WorkflowExecutionSpeed
  logHistory: number | 'unlimited'
  appRequestRateLimit: number
}
