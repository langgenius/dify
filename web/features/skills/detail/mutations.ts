import type { SkillDetailResponse } from '@dify/contracts/api/console/workspaces/types.gen'

export function createSkillDraftMutationCoordinator(
  skillId: string,
  onMutationResult: (detail: SkillDetailResponse) => void,
) {
  let latestDetail: SkillDetailResponse | undefined
  let pendingDraftFlush: (() => void) | undefined
  let queue = Promise.resolve()

  return {
    skillId,
    get latestDetail() {
      return latestDetail
    },
    updateLatestDetail(detail: SkillDetailResponse) {
      latestDetail = detail
    },
    registerPendingDraftFlush(flush: () => void) {
      pendingDraftFlush = flush
      return () => {
        if (pendingDraftFlush === flush) pendingDraftFlush = undefined
      }
    },
    /**
     * Queues a save of the open file's unsaved edits. A file operation that changes the file's path
     * calls it first, so the edits are saved under the old path and move with the file.
     */
    flushPendingDraft() {
      pendingDraftFlush?.()
    },
    runMutation(mutation: (expectedUpdatedAt: number) => Promise<SkillDetailResponse>) {
      const operation = queue.then(async () => {
        if (!latestDetail) throw new Error('skill detail is required')

        const nextDetail = await mutation(latestDetail.updated_at)
        if (!latestDetail || nextDetail.updated_at >= latestDetail.updated_at) {
          latestDetail = nextDetail
          // The queue runs mutations one at a time, so even results with the same timestamp must
          // be applied in order. Metadata writes return the skill without its files.
          onMutationResult(nextDetail)
        }

        return nextDetail
      })
      queue = operation.then(
        () => undefined,
        () => undefined,
      )
      return operation
    },
  } as const
}

export type SkillDraftMutationCoordinator = ReturnType<typeof createSkillDraftMutationCoordinator>

export function runSkillDraftMutation(
  coordinator: SkillDraftMutationCoordinator,
  mutation: (expectedUpdatedAt: number) => Promise<SkillDetailResponse>,
) {
  return coordinator.runMutation(mutation)
}
