export const ProcessStatus = {
  WAITING: 'waiting',
  PROCESSING: 'processing',
  COMPLETED: 'completed',
  ERROR: 'error',
} as const

export type ProcessStatus = (typeof ProcessStatus)[keyof typeof ProcessStatus]
