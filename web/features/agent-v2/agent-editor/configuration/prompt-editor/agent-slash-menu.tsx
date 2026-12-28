import type { LexicalNode } from 'lexical'
import type { KeyboardEvent as ReactKeyboardEvent, Ref, RefObject } from 'react'
import type { AgentOrchestrateAddAction } from '../add-actions-context'
import type { SlashMenuCategory, SlashMenuView } from './slash'
import type {
  InlineTriggerMatch,
  InlineTriggerRule,
} from '@/app/components/base/prompt-editor/plugins/inline-trigger-menu/types'
import type {
  AgentFileNode,
  AgentKnowledgeRetrievalItem,
  AgentSkill,
  AgentTool,
} from '@/features/agent-v2/agent-composer/form-state'
import type { AgentProviderToolDefaultValue } from '@/features/agent-v2/agent-composer/store-modules/tools'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { $createTextNode, $getRoot } from 'lexical'
import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useInlineTriggerMenuContext } from '@/app/components/base/prompt-editor/plugins/inline-trigger-menu/context'
import {
  InlineTriggerMenuPopup,
  InlineTriggerMenuRoot,
} from '@/app/components/base/prompt-editor/plugins/inline-trigger-menu/inline-trigger-menu'
import {
  $readInlineTriggerMatch,
  replaceInlineTriggerMatch,
} from '@/app/components/base/prompt-editor/plugins/inline-trigger-menu/match'
import { useInlineMenuKeyboard } from '@/app/components/base/prompt-editor/plugins/inline-trigger-menu/use-inline-menu-keyboard'
import { $createRosterReferenceBlockNode } from '@/app/components/base/prompt-editor/plugins/roster-reference-block/node'
import { AgentPromptSlashMenu } from './slash'

export type AgentPromptSlashActions = {
  openFromToolbar: () => void
  close: () => void
}

type AgentPromptSlashMenuPluginProps = {
  pickerId: string
  readOnly: boolean
  skills: AgentSkill[]
  files: AgentFileNode[]
  configuredTools: AgentTool[]
  knowledgeRetrievals: AgentKnowledgeRetrievalItem[]
  canAddWorkspaceSkill: boolean
  toolbarButtonRef: RefObject<HTMLButtonElement | null>
  onAddProviderTools: (tools: AgentProviderToolDefaultValue[]) => void
  onAddCliTool?: AgentOrchestrateAddAction
  onAddFile?: AgentOrchestrateAddAction
  onAddKnowledge?: AgentOrchestrateAddAction
  onAddSkill?: AgentOrchestrateAddAction
  onOpenChange: (open: boolean) => void
  ref?: Ref<AgentPromptSlashActions>
}

const SLASH_RULES: readonly InlineTriggerRule[] = [
  { char: '/', requireBoundary: true, maxLength: 0 },
]
const IMPERATIVE_SLASH_RULES: readonly InlineTriggerRule[] = [
  { char: '/', requireBoundary: false, maxLength: 0 },
]
const ROSTER_TOKEN_RE = /\[§[^§]+§\]/gu

function buildTokenNodes(tokenString: string): LexicalNode[] {
  const matches = tokenString.match(ROSTER_TOKEN_RE)
  if (!matches?.length) return [$createTextNode(tokenString)]

  const nodes: LexicalNode[] = []
  matches.forEach((token, index) => {
    if (index > 0) nodes.push($createTextNode(' '))
    nodes.push($createRosterReferenceBlockNode(token))
  })
  return nodes
}

function $appendTokensAtEnd(tokenString: string) {
  const root = $getRoot()
  const currentText = root.getTextContent()
  const needsLeadingSpace = currentText.length > 0 && !/\s$/u.test(currentText)
  const trailingSpaceNode = $createTextNode(' ')
  const nodesToInsert: LexicalNode[] = [
    ...(needsLeadingSpace ? [$createTextNode(' ')] : []),
    ...buildTokenNodes(tokenString),
    trailingSpaceNode,
  ]
  root.selectEnd().insertNodes(nodesToInsert)
  trailingSpaceNode.selectEnd()
}

function getSlashMenuItems(container: HTMLElement | null): HTMLElement[] {
  return Array.from(
    container?.querySelectorAll<HTMLElement>('[data-agent-prompt-menu-item]') ?? [],
  ).filter(
    (item) => !item.hasAttribute('disabled') && item.getAttribute('aria-disabled') !== 'true',
  )
}

function resolveNavigationIndex(
  key: 'ArrowDown' | 'ArrowUp' | 'Home' | 'End',
  currentIndex: number,
  length: number,
): number {
  if (key === 'Home') return 0
  if (key === 'End') return length - 1
  if (currentIndex === -1) return key === 'ArrowDown' ? 0 : length - 1
  return (currentIndex + (key === 'ArrowDown' ? 1 : -1) + length) % length
}

function isExpandableMenuItem(item: HTMLElement | undefined): boolean {
  return Boolean(
    item?.hasAttribute('data-agent-prompt-menu-category') || item?.hasAttribute('aria-expanded'),
  )
}

function getMenuItemAnnouncement(item: HTMLElement | undefined): string {
  if (!item) return ''
  const label = (item.getAttribute('aria-label') || item.textContent || '')
    .replace(/\s+/gu, ' ')
    .trim()
  const expanded = item.getAttribute('aria-expanded')
  if (expanded === 'true') return `${label} expanded`
  if (expanded === 'false') return `${label} collapsed`
  return label
}

function applyActiveMenuItem(
  items: HTMLElement[],
  index: number,
  activeItemIndexRef: RefObject<number>,
  liveRegion: HTMLSpanElement | null,
  announce: boolean,
) {
  activeItemIndexRef.current = index
  items.forEach((item, itemIndex) => {
    item.toggleAttribute('data-agent-prompt-menu-active', itemIndex === index)
  })
  const activeItem = index >= 0 ? items[index] : undefined
  activeItem?.scrollIntoView?.({ block: 'nearest' })
  if (!announce) {
    if (liveRegion && liveRegion.textContent) liveRegion.textContent = ''
    return
  }
  const announcement = getMenuItemAnnouncement(activeItem)
  if (liveRegion && liveRegion.textContent !== announcement) liveRegion.textContent = announcement
}

function AgentSlashMenuBody({
  pickerId,
  readOnly,
  skills,
  files,
  configuredTools,
  knowledgeRetrievals,
  canAddWorkspaceSkill,
  toolbarButtonRef,
  onAddProviderTools,
  onAddCliTool,
  onAddFile,
  onAddKnowledge,
  onAddSkill,
  onOpenChange,
  ref,
}: AgentPromptSlashMenuPluginProps) {
  const [editor] = useLexicalComposerContext()
  const { t } = useTranslation(['agentV2'])
  const { session, sessionRef, popupRef, dismiss, clearSession, openImperatively } =
    useInlineTriggerMenuContext()

  const liveRegionRef = useRef<HTMLSpanElement | null>(null)
  const parentItemIndexRef = useRef(-1)
  const activeItemIndexRef = useRef(-1)
  const pendingAddMatchRef = useRef<InlineTriggerMatch | null>(null)
  const lastAppliedSessionIdRef = useRef(-1)

  const sessionId = session?.id ?? -1
  const [viewState, setViewState] = useState<{ sessionId: number; view: SlashMenuView } | null>(
    null,
  )
  const [autoFocusState, setAutoFocusState] = useState<{
    sessionId: number
    enabled: boolean
  } | null>(null)

  const isOpen = !readOnly && Boolean(session)
  const view: SlashMenuView = viewState?.sessionId === sessionId ? viewState.view : 'main'
  const autoFocusMenu = autoFocusState?.sessionId === sessionId && autoFocusState.enabled

  const categories: SlashMenuCategory[] = [
    {
      key: 'skills',
      label: t(($) => $['agentDetail.configure.skills.label']),
      icon: 'i-ri-box-3-line',
    },
    {
      key: 'files',
      label: t(($) => $['agentDetail.configure.files.label']),
      icon: 'i-ri-file-line',
    },
    {
      key: 'tools',
      label: t(($) => $['agentDetail.configure.tools.label']),
      icon: 'i-ri-box-3-line',
    },
    {
      key: 'knowledge',
      label: t(($) => $['agentDetail.configure.knowledgeRetrieval.label']),
      icon: 'i-ri-book-open-line',
    },
  ]

  const setActiveMenuItem = (items: HTMLElement[], index: number) =>
    applyActiveMenuItem(items, index, activeItemIndexRef, liveRegionRef.current, !autoFocusMenu)

  const activateMenuItem = (item: HTMLElement | undefined) => {
    if (!item) return
    if (item.hasAttribute('data-agent-prompt-menu-category')) {
      const items = getSlashMenuItems(popupRef.current)
      const itemIndex = items.indexOf(item)
      parentItemIndexRef.current =
        itemIndex >= 0 ? itemIndex : Math.max(0, activeItemIndexRef.current)
      activeItemIndexRef.current = 0
    }
    item.click()
  }

  const returnToMain = () => {
    activeItemIndexRef.current = Math.max(0, parentItemIndexRef.current)
    setViewState({ sessionId, view: 'main' })
  }

  const handleOpenCategory = (nextView: Exclude<SlashMenuView, 'main'>) => {
    parentItemIndexRef.current = Math.max(
      0,
      categories.findIndex((category) => category.key === nextView),
    )
    activeItemIndexRef.current = 0
    setViewState({ sessionId, view: nextView })
  }

  useImperativeHandle(ref, () => ({
    openFromToolbar() {
      if (readOnly || !editor.isEditable()) return
      if (sessionRef.current) {
        dismiss()
        return
      }

      let insertedMatch: InlineTriggerMatch | null = null
      editor.update(
        () => {
          $getRoot().selectEnd().insertText('/')
          insertedMatch = $readInlineTriggerMatch(IMPERATIVE_SLASH_RULES)
        },
        { discrete: true },
      )

      if (!insertedMatch) return
      const nextSession = openImperatively(insertedMatch)
      if (nextSession) {
        setViewState({ sessionId: nextSession.id, view: 'main' })
        setAutoFocusState({ sessionId: nextSession.id, enabled: true })
      }
    },
    close() {
      dismiss()
    },
  }))

  useLayoutEffect(() => {
    if (!isOpen) {
      activeItemIndexRef.current = -1
      parentItemIndexRef.current = -1
      lastAppliedSessionIdRef.current = -1
      if (liveRegionRef.current) liveRegionRef.current.textContent = ''
      return
    }

    if (lastAppliedSessionIdRef.current !== sessionId) {
      lastAppliedSessionIdRef.current = sessionId
      activeItemIndexRef.current = autoFocusMenu ? 0 : -1
      parentItemIndexRef.current = -1
    }

    const items = getSlashMenuItems(popupRef.current)
    if (!items.length) return

    const defaultIndex = autoFocusMenu || view !== 'main' ? 0 : -1
    const targetIndex =
      activeItemIndexRef.current < 0
        ? defaultIndex
        : Math.min(activeItemIndexRef.current, items.length - 1)
    applyActiveMenuItem(
      items,
      targetIndex,
      activeItemIndexRef,
      liveRegionRef.current,
      !autoFocusMenu,
    )
    if (autoFocusMenu && targetIndex >= 0) items[targetIndex]?.focus({ preventScroll: true })
  }, [autoFocusMenu, isOpen, popupRef, sessionId, view])

  useEffect(() => {
    return () => onOpenChange(false)
  }, [onOpenChange])

  const moveEditorActiveItem = (key: 'ArrowDown' | 'ArrowUp' | 'Home' | 'End') => {
    const items = getSlashMenuItems(popupRef.current)
    if (!items.length) return false
    setActiveMenuItem(items, resolveNavigationIndex(key, activeItemIndexRef.current, items.length))
    return true
  }

  const activateEditorActiveItem = () => {
    const items = getSlashMenuItems(popupRef.current)
    const activeItem =
      activeItemIndexRef.current >= 0 ? items[activeItemIndexRef.current] : undefined
    if (!activeItem) return false
    activateMenuItem(activeItem)
    return true
  }

  useInlineMenuKeyboard({
    open: isOpen && !autoFocusMenu,
    onArrowDown: () => moveEditorActiveItem('ArrowDown'),
    onArrowUp: () => moveEditorActiveItem('ArrowUp'),
    onHome: () => moveEditorActiveItem('Home'),
    onEnd: () => moveEditorActiveItem('End'),
    onArrowRight: () => {
      const items = getSlashMenuItems(popupRef.current)
      const activeItem =
        activeItemIndexRef.current >= 0 ? items[activeItemIndexRef.current] : undefined
      if (!isExpandableMenuItem(activeItem)) return false
      activateMenuItem(activeItem)
      return true
    },
    onArrowLeft: () => {
      if (view === 'main') return false
      returnToMain()
      return true
    },
    onEnter: activateEditorActiveItem,
    onSpace: activateEditorActiveItem,
    onEscape: () => {
      dismiss()
      return true
    },
  })

  const handleFocusedPopupKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing || event.ctrlKey || event.metaKey || event.altKey) return

    const menuElement = popupRef.current
    if (!menuElement) return
    const activeElement = menuElement.ownerDocument.activeElement
    if (!menuElement.contains(activeElement)) return

    if (event.key === 'Tab') {
      event.preventDefault()
      event.stopPropagation()
      dismiss()
      if (event.shiftKey) editor.getRootElement()?.focus()
      else toolbarButtonRef.current?.focus()
      return
    }

    if (event.shiftKey) return

    if (event.key === 'ArrowLeft' && view !== 'main') {
      event.preventDefault()
      event.stopPropagation()
      returnToMain()
      return
    }

    const items = getSlashMenuItems(menuElement)
    if (!items.length) return
    const currentIndex = items.findIndex((item) => item === activeElement)

    if (event.key === 'ArrowRight') {
      const currentItem = items[currentIndex]
      if (isExpandableMenuItem(currentItem)) {
        event.preventDefault()
        event.stopPropagation()
        activateMenuItem(currentItem)
      }
      return
    }

    if (
      event.key !== 'ArrowDown' &&
      event.key !== 'ArrowUp' &&
      event.key !== 'Home' &&
      event.key !== 'End'
    )
      return

    event.preventDefault()
    event.stopPropagation()

    const nextIndex = resolveNavigationIndex(event.key, currentIndex, items.length)
    setActiveMenuItem(items, nextIndex)
    items[nextIndex]?.focus()
  }

  const wrapAddAction = (
    action?: AgentOrchestrateAddAction,
  ): AgentOrchestrateAddAction | undefined => {
    if (!action) return undefined
    return (options) => {
      pendingAddMatchRef.current = sessionRef.current
      dismiss()
      action(options)
    }
  }

  const handleInsertToken = (token: string) => {
    const match = sessionRef.current ?? pendingAddMatchRef.current
    pendingAddMatchRef.current = null
    clearSession()
    if (match) {
      replaceInlineTriggerMatch(editor, match, () => buildTokenNodes(token), {
        leadingSpace: true,
        trailingSpace: true,
        onFallback: () => $appendTokensAtEnd(token),
      })
    } else {
      editor.update(() => $appendTokensAtEnd(token), { discrete: true })
    }
    editor.focus()
  }

  return (
    <>
      <span ref={liveRegionRef} className="sr-only" aria-live="polite" />
      <InlineTriggerMenuPopup
        open={isOpen}
        id={pickerId}
        role="dialog"
        aria-label={t(($) => $['agentDetail.configure.prompt.insert.label'])}
        side="bottom"
        align="start"
        sideOffset={4}
        collisionPadding={8}
        keepEditorFocus={!autoFocusMenu}
        initialFocus={autoFocusMenu ? () => getSlashMenuItems(popupRef.current)[0] ?? null : false}
      >
        <div role="presentation" onKeyDown={handleFocusedPopupKeyDown}>
          <AgentPromptSlashMenu
            view={view}
            categories={categories}
            skills={skills}
            files={files}
            configuredTools={configuredTools}
            onAddProviderTools={onAddProviderTools}
            onAddCliTool={wrapAddAction(onAddCliTool)}
            onAddFile={wrapAddAction(onAddFile)}
            onAddKnowledge={wrapAddAction(onAddKnowledge)}
            onAddSkill={wrapAddAction(onAddSkill)}
            canAddWorkspaceSkill={canAddWorkspaceSkill}
            knowledgeRetrievals={knowledgeRetrievals}
            onBack={returnToMain}
            onOpenCategory={handleOpenCategory}
            onInsertToken={handleInsertToken}
          />
        </div>
      </InlineTriggerMenuPopup>
    </>
  )
}

export function AgentPromptSlashMenuPlugin(props: AgentPromptSlashMenuPluginProps) {
  const { readOnly, toolbarButtonRef, onOpenChange } = props

  return (
    <InlineTriggerMenuRoot
      triggers={SLASH_RULES}
      enabled={!readOnly}
      ignoreOutsideRefs={[toolbarButtonRef]}
      onSessionChange={(next) => onOpenChange(Boolean(next))}
    >
      <AgentSlashMenuBody {...props} />
    </InlineTriggerMenuRoot>
  )
}
