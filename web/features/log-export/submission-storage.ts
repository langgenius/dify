import type { ZodType } from 'zod'
import type { LogExportKind } from './types'
import { z } from 'zod'

const submissionSchema = z.object({
  taskId: z.string(),
  timezone: z.string().optional(),
  body: z.unknown(),
})

export function logExportSubmissionStorageKey(
  workspaceId: string | undefined,
  kind: LogExportKind,
  targetId: string,
) {
  if (workspaceId) return `dify-log-export-submission:${workspaceId}:${kind}:${targetId}`
}

export function writeLogExportSubmission(
  key: string,
  submission: z.infer<typeof submissionSchema>,
) {
  try {
    globalThis.sessionStorage.setItem(key, JSON.stringify(submission))
  } catch {
    // The current page can still retry using its in-memory submission.
  }
}

export function readLogExportSubmissionBody<TBody>(
  key: string,
  taskId: string,
  timezone: string | undefined,
  bodySchema: ZodType<TBody>,
) {
  try {
    const raw = globalThis.sessionStorage.getItem(key)
    if (!raw) return
    const submission = submissionSchema.safeParse(JSON.parse(raw))
    if (
      !submission.success ||
      submission.data.taskId !== taskId ||
      submission.data.timezone !== timezone
    )
      return

    const body = bodySchema.safeParse(submission.data.body)
    if (body.success) return body.data
  } catch {
    // Ignore unavailable storage and invalid snapshots.
  }
}
