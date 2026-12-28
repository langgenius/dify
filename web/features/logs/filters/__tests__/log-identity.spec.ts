import type { LogExportIdentityLabel } from '@dify/contracts/api/console/apps/types.gen'
import { zAgentLogExportCreatePayload } from '@dify/contracts/api/console/agent/zod.gen'
import {
  zConversationLogExportCreatePayload,
  zWorkflowLogExportCreatePayload,
} from '@dify/contracts/api/console/apps/zod.gen'
import { act, renderHook } from '@testing-library/react'
import { MAX_LOG_IDENTITIES_PER_SOURCE, useLogIdentityOptions } from '../log-identity'

const endUserA: LogExportIdentityLabel = { id: 'eu-1', label: 'user-1', source: 'end-user' }
const endUserB: LogExportIdentityLabel = { id: 'eu-2', label: 'user-2', source: 'end-user' }
const endUserC: LogExportIdentityLabel = { id: 'eu-3', label: 'user-3', source: 'end-user' }

describe('MAX_LOG_IDENTITIES_PER_SOURCE', () => {
  it('stays aligned with the generated log export contract max length', () => {
    const validIds = Array.from(
      { length: MAX_LOG_IDENTITIES_PER_SOURCE },
      (_, index) => `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`,
    )
    const tooManyIds = [...validIds, '00000000-0000-4000-8000-999999999999']

    for (const schema of [
      zConversationLogExportCreatePayload,
      zWorkflowLogExportCreatePayload,
      zAgentLogExportCreatePayload,
    ]) {
      expect(schema.safeParse({ end_user_ids: validIds, account_ids: validIds }).success).toBe(true)
      expect(schema.safeParse({ end_user_ids: tooManyIds }).success).toBe(false)
      expect(schema.safeParse({ account_ids: tooManyIds }).success).toBe(false)
    }
  })
})

describe('useLogIdentityOptions', () => {
  it('does not leak an older filter snapshot into unfiltered views during placeholder data', () => {
    const { result, rerender } = renderHook(
      (props: {
        listedIdentities: LogExportIdentityLabel[]
        hasSelectedIdentities: boolean
        isPlaceholderData: boolean
      }) => useLogIdentityOptions(props),
      {
        initialProps: {
          listedIdentities: [endUserA, endUserB],
          hasSelectedIdentities: false,
          isPlaceholderData: false,
        },
      },
    )

    // Filter by an identity -> captures snapshot [A, B].
    act(() => {
      result.current.captureSnapshotIfUnfiltered(true)
    })
    rerender({
      listedIdentities: [endUserA],
      hasSelectedIdentities: true,
      isPlaceholderData: false,
    })
    expect(result.current.options).toEqual([endUserA, endUserB])
    expect(result.current.snapshot).toEqual([endUserA, endUserB])

    // Clear selection -> unfiltered view uses listedIdentities and empties exported snapshot.
    rerender({
      listedIdentities: [endUserC],
      hasSelectedIdentities: false,
      isPlaceholderData: false,
    })
    expect(result.current.options).toEqual([endUserC])
    expect(result.current.snapshot).toEqual([])

    // Change period while unfiltered -> placeholder data must NOT revert to old snapshot [A, B].
    rerender({
      listedIdentities: [endUserC],
      hasSelectedIdentities: false,
      isPlaceholderData: true,
    })
    expect(result.current.options).toEqual([endUserC])
    expect(result.current.snapshot).toEqual([])
  })
})
