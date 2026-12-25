import type {
  AgentCallCandidateRef,
  CallTargetIdentity,
} from '@dify/contracts/api/console/agent/types.gen'
import type { LexicalEditor, NodeKey } from 'lexical'
import type { Ref } from 'react'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import {
  Popover,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverTitle,
} from '@langgenius/dify-ui/popover'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import {
  $createTextNode,
  $getNodeByKey,
  $getRoot,
  $getSelection,
  $isRangeSelection,
  $isTextNode,
} from 'lexical'
import { useEffect, useImperativeHandle, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { $createRosterReferenceBlockNode } from '@/app/components/base/prompt-editor/plugins/roster-reference-block/node'
import { agentComposerPromptAtom } from '@/features/agent-v2/agent-composer/store-modules/prompt'
import { ConnectExternalAgentDialog } from '@/features/agent-v2/roster/components/connect-external-agent'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { throwError } from '@/utils/throw-error'
import { CallAgentPicker } from '../call-agents/picker'
import { formatPromptAgentReference, getPromptAgentReferenceIds } from './agent-references'

export type AgentPromptCallAgents = {
  agentId: string
  candidates: readonly AgentCallCandidateRef[]
  onAdd?: (target: CallTargetIdentity) => Promise<unknown>
}

export type AgentPromptMentionActions = {
  insertMention: () => void
}

type MentionMatch = {
  key: NodeKey
  start: number
  end: number
  text: string
  query: string
}

type MentionSession = MentionMatch & {
  anchor: { contextElement: HTMLElement; getBoundingClientRect: () => DOMRect }
}

function $readMentionMatch(): MentionMatch | null {
  const selection = $getSelection()
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) return null
  const { anchor } = selection
  const node = anchor.getNode()
  if (anchor.type !== 'text' || !$isTextNode(node)) return null

  const before = node.getTextContent().slice(0, anchor.offset)
  const match = /(?:^|\s)(@([^\s@/]*))$/u.exec(before)
  if (!match) return null
  const [, text = '@', query = ''] = match
  return { key: node.getKey(), start: anchor.offset - text.length, end: anchor.offset, text, query }
}

function getMentionAnchor(root: HTMLElement, textLength: number): MentionSession['anchor'] {
  const selection = root.ownerDocument.getSelection()
  const node = selection?.anchorNode
  const range = selection?.rangeCount ? selection.getRangeAt(0).cloneRange() : undefined
  if (
    range &&
    node?.nodeType === Node.TEXT_NODE &&
    selection &&
    selection.anchorOffset >= textLength
  ) {
    const start = selection.anchorOffset - textLength
    range.setStart(node, start)
    range.setEnd(node, start + 1)
  }
  return {
    contextElement: root,
    getBoundingClientRect: () => {
      const rect = range?.getBoundingClientRect()
      return rect && (rect.width || rect.height) ? rect : root.getBoundingClientRect()
    },
  }
}

function insertAgentReference(editor: LexicalEditor, mention: MentionMatch, token: string) {
  let inserted = false
  editor.update(
    () => {
      const node = $getNodeByKey(mention.key)
      if (!$isTextNode(node)) return
      const text = node.getTextContent()
      if (text.slice(mention.start, mention.end) !== mention.text) return

      const selection = node.select(mention.start, mention.end)
      const reference = $createRosterReferenceBlockNode(token)
      selection.insertNodes(
        /\s/u.test(text[mention.end] ?? '') ? [reference] : [reference, $createTextNode(' ')],
      )
      inserted = true
    },
    { discrete: true },
  )
  return inserted
}

export function AgentPromptMentions({
  agentId,
  candidates,
  onAdd,
  pickerId,
  onPickerOpenChange,
  ref,
}: Omit<AgentPromptCallAgents, 'onAdd'> & {
  onAdd: NonNullable<AgentPromptCallAgents['onAdd']>
  pickerId: string
  onPickerOpenChange: (open: boolean) => void
  ref?: Ref<AgentPromptMentionActions>
}) {
  const [editor] = useLexicalComposerContext()
  const { t } = useTranslation(['agentRoster', 'common'])
  const queryClient = useQueryClient()
  const prompt = useAtomValue(agentComposerPromptAtom)
  const addedAgentIds = getPromptAgentReferenceIds(prompt)
  const describeError = useRequestErrorDescriber()
  const fallback = t(($) => $['api.actionFailed'], { ns: 'common' })
  const [popupOpen, setPopupOpen] = useState(false)
  const [session, setSession] = useState<MentionSession>()
  const [pendingTargetId, setPendingTargetId] = useState<string>()
  const [error, setError] = useState<string>()
  const [connectDialog] = useState(() => createDialogHandle())
  const searchInputRef = useRef<HTMLInputElement>(null)
  const openRef = useRef(false)
  const savingRef = useRef(false)
  const activeRef = useRef(false)
  const restoreFocusRef = useRef(false)
  const connectRequestRef = useRef<{ session: MentionSession; waitingForPicker: boolean }>(
    undefined,
  )

  useImperativeHandle(
    ref,
    () => ({
      insertMention() {
        if (!editor.isEditable() || openRef.current || savingRef.current) return

        editor.focus(() => {
          editor.update(() => {
            const root = $getRoot()
            const text = root.getTextContent()
            const trigger = text && !/\s$/u.test(text) ? ' @' : '@'
            root.selectEnd().insertText(trigger)
          })
        })
      },
    }),
    [editor],
  )

  useEffect(() => {
    activeRef.current = true
    const unregister = editor.registerUpdateListener(
      ({ editorState, prevEditorState, dirtyLeaves }) => {
        const root = editor.getRootElement()
        if (
          openRef.current ||
          savingRef.current ||
          !dirtyLeaves.size ||
          editor.isComposing() ||
          !root?.contains(root.ownerDocument.activeElement)
        )
          return

        const match = editorState.read($readMentionMatch)
        if (!match) return
        const previousMatch = prevEditorState.read($readMentionMatch)
        if (
          previousMatch?.key === match.key &&
          previousMatch.end === match.end &&
          previousMatch.text === match.text
        )
          return

        openRef.current = true
        setError(undefined)
        setSession({ ...match, anchor: getMentionAnchor(root, match.text.length) })
        setPopupOpen(true)
        onPickerOpenChange(true)
      },
    )
    return () => {
      activeRef.current = false
      unregister()
      onPickerOpenChange(false)
    }
  }, [editor, onPickerOpenChange])

  function closePicker(restoreFocus: boolean) {
    restoreFocusRef.current = restoreFocus
    openRef.current = false
    setPopupOpen(false)
    onPickerOpenChange(false)
  }

  async function pickAgent(
    mention: MentionSession,
    target: CallTargetIdentity,
    readName: () => Promise<string>,
  ) {
    if (savingRef.current || addedAgentIds.has(target.id.toLowerCase())) return
    savingRef.current = true
    setPendingTargetId(target.id)
    setError(undefined)
    return await runWithCleanup(
      async () => {
        try {
          const token = formatPromptAgentReference(target.id, await readName())
          const alreadyConfigured = candidates.some(
            (candidate) => candidate.kind === target.kind && candidate.agent_id === target.id,
          )
          if (!activeRef.current || !editor.isEditable()) return
          if (!alreadyConfigured && (await onAdd(target)) === false) throwError(new Error(fallback))
          if (!activeRef.current || !editor.isEditable()) return
          if (!insertAgentReference(editor, mention, token)) throwError(new Error(fallback))
          closePicker(true)
          editor.focus()
        } catch (failure) {
          if (!activeRef.current) return
          setError(describeError(failure, fallback))
          if (!openRef.current) {
            openRef.current = true
            setSession(mention)
            setPopupOpen(true)
            onPickerOpenChange(true)
          }
        }
      },
      () => {
        savingRef.current = false
        if (activeRef.current) setPendingTargetId(undefined)
      },
    )
  }

  return (
    <>
      <Popover
        open={popupOpen}
        onOpenChange={(open, details) => {
          if (open) return
          if (savingRef.current) details.cancel()
          else closePicker(details.reason === 'escape-key')
        }}
        onOpenChangeComplete={(open) => {
          const request = connectRequestRef.current
          if (open || !request?.waitingForPicker) return
          request.waitingForPicker = false
          connectDialog.open(null)
        }}
      >
        {session && (
          <PopoverPortal>
            <PopoverPositioner anchor={session.anchor} align="start" sideOffset={6}>
              <PopoverPopup
                id={pickerId}
                className="w-100 max-w-[calc(100vw-1rem)] overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg backdrop-blur-[5px]"
                initialFocus={searchInputRef}
                finalFocus={() => (restoreFocusRef.current ? editor.getRootElement() : false)}
              >
                <PopoverTitle className="sr-only">
                  {t(($) => $['roster.nodeSelector.dialogLabel'])}
                </PopoverTitle>
                <CallAgentPicker
                  agentId={agentId}
                  addedAgentIds={addedAgentIds}
                  pending={pendingTargetId !== undefined}
                  pendingTargetId={pendingTargetId}
                  error={error}
                  initialSearch={session.query}
                  searchInputRef={searchInputRef}
                  onSelect={(agent) =>
                    void pickAgent(session, agent.target, async () => agent.name)
                  }
                  onConnectExternal={() => {
                    connectRequestRef.current = { session, waitingForPicker: true }
                    closePicker(false)
                  }}
                />
              </PopoverPopup>
            </PopoverPositioner>
          </PopoverPortal>
        )}
      </Popover>
      <ConnectExternalAgentDialog
        handle={connectDialog}
        finalFocus={() => editor.getRootElement()}
        onConnected={(targetId) => {
          const request = connectRequestRef.current
          connectRequestRef.current = undefined
          if (!request) return
          void pickAgent(request.session, { id: targetId, kind: 'external' }, async () => {
            const detail = await queryClient.query(
              consoleQuery.externalAgents.byAgentId.get.queryOptions({
                input: { params: { agent_id: targetId } },
                meta: { errorToast: false },
              }),
            )
            return detail.asset.name
          })
        }}
      />
    </>
  )
}
