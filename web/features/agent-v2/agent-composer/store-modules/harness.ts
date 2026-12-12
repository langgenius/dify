import type { AgentHarnessProfile } from '@dify/contracts/api/console/agent/types.gen'
import type { DraftFieldUpdate } from './utils'
import { atom, useAtomValue, useSetAtom } from 'jotai'
import { agentComposerDraftAtom } from '../store'
import { resolveDraftFieldUpdate } from './utils'

export const agentComposerHarnessProfileAtom = atom(
  (get) => get(agentComposerDraftAtom).harnessProfile,
  (get, set, profileUpdate: DraftFieldUpdate<AgentHarnessProfile>) => {
    const draft = get(agentComposerDraftAtom)

    set(agentComposerDraftAtom, {
      ...draft,
      harnessProfile: resolveDraftFieldUpdate(draft.harnessProfile, profileUpdate),
    })
  },
)

export function useHarnessProfile() {
  return useAtomValue(agentComposerHarnessProfileAtom)
}

export function useSetHarnessProfile() {
  return useSetAtom(agentComposerHarnessProfileAtom)
}
