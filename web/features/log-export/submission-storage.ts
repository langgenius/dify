import type { ZodType } from 'zod'
import type { LogExportKind } from './types'
import { z } from 'zod'
import { createSessionStorageItem, createStorageItemFamily } from '@/utils/storage'

const submissionSchema = z.object({
  taskId: z.string(),
  timezone: z.string().optional(),
  body: z.unknown(),
})

type LogExportSubmissionSnapshot = z.infer<typeof submissionSchema>

const isSubmissionSnapshot = (stored: unknown): stored is LogExportSubmissionSnapshot =>
  submissionSchema.safeParse(stored).success

const submissionStorageItems = createStorageItemFamily((key: string) =>
  createSessionStorageItem(key, { is: isSubmissionSnapshot }),
)

export function logExportSubmissionStorageKey(
  workspaceId: string | undefined,
  kind: LogExportKind,
  targetId: string,
) {
  if (workspaceId) return `dify-log-export-submission:${workspaceId}:${kind}:${targetId}`
}

export function writeLogExportSubmission(key: string, submission: LogExportSubmissionSnapshot) {
  if (typeof window === 'undefined') return
  submissionStorageItems(key).set(submission)
}

export function readLogExportSubmissionBody<TBody>(
  key: string,
  taskId: string,
  timezone: string | undefined,
  bodySchema: ZodType<TBody>,
) {
  const submission = submissionStorageItems(key).get()
  if (!submission || submission.taskId !== taskId || submission.timezone !== timezone) return

  const body = bodySchema.safeParse(submission.body)
  if (body.success) return body.data
}
