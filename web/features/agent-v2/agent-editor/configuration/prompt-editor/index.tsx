import type { LexicalNode } from 'lexical'
import type {
  MouseEvent,
  KeyboardEvent as ReactKeyboardEvent,
  PointerEvent as ReactPointerEvent,
} from 'react'
import type { AgentPromptCallAgents, AgentPromptMentionActions } from './agent-mentions'
import type { TextRange } from './options'
import type { SlashMenuCategory, SlashMenuView } from './slash'
import type { RosterReferenceToken } from '@/app/components/base/prompt-editor/plugins/roster-reference-block/utils'
import type {
  AgentFileNode,
  AgentSkill,
  AgentTool,
} from '@/features/agent-v2/agent-composer/form-state'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Kbd } from '@langgenius/dify-ui/kbd'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { useQuery } from '@tanstack/react-query'
import { useClipboard } from 'foxact/use-clipboard'
import { useAtom, useAtomValue, useSetAtom, useStore } from 'jotai'
import {
  $getRoot,
  $getSelection,
  $isElementNode,
  $isRangeSelection,
  $isTextNode,
  COMMAND_PRIORITY_LOW,
  SELECTION_CHANGE_COMMAND,
} from 'lexical'
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import PromptEditor from '@/app/components/base/prompt-editor'
import BlockIcon from '@/app/components/workflow/block-icon'
import { BlockEnum } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import {
  agentComposerKnowledgeRetrievalsAtom,
  getVisibleKnowledgeRetrievals,
} from '@/features/agent-v2/agent-composer/store-modules/knowledge'
import { agentComposerPromptAtom } from '@/features/agent-v2/agent-composer/store-modules/prompt'
import {
  addProviderToolsAtom,
  agentComposerToolsAtom,
} from '@/features/agent-v2/agent-composer/store-modules/tools'
import { ENABLE_AGENT_CLI_TOOLS } from '@/features/agent-v2/agent-editor/feature-flags'
import { agentKnowledgeFsEnabledAtom } from '@/features/knowledge-fs-availability/state'
import { consoleQuery } from '@/service/console'
import { useAgentCollaborationContext } from '../../collaboration/context'
import { AgentCollaborators } from '../../collaboration/presence'
import { AgentPromptPresence } from '../../collaboration/prompt-presence'
import { useAgentOrchestrateAddActions } from '../add-actions-context'
import { useCallAgentReferences } from '../call-agents/queries'
import { useCallAgentPresentation } from '../call-agents/use-agent-presentation'
import { AgentConfigureTipContent } from '../common/tip-content'
import {
  useAgentConfigFiles,
  useAgentConfigSkills,
  useAgentWorkspaceSkillBindings,
} from '../config-context'
import { useAgentOrchestrateReadOnly } from '../read-only-context'
import { AgentPromptMentions } from './agent-mentions'
import { useAgentPromptToolIconResolver } from './hooks'
import { insertTokenAtTextRange, replaceTrailingSlashWithToken } from './options'
import { AgentPromptSlashMenu } from './slash'

function AgentPromptPlaceholder({ insertLabel, text }: { insertLabel: string; text: string }) {
  return (
    <span className="flex items-center gap-0.5 system-sm-regular whitespace-nowrap text-components-input-text-placeholder">
      <span>{text}</span>
      <Kbd>/</Kbd>
      <span className="underline decoration-dotted underline-offset-2">{insertLabel}</span>
    </span>
  )
}

function getProviderToolFromToken(token: RosterReferenceToken, tools: AgentTool[]) {
  if (token.kind !== 'tool' && token.kind !== 'tool-all') return

  return tools.find(
    (tool) =>
      tool.kind === 'provider' &&
      (token.id === tool.id ||
        token.id === `${tool.id}/*` ||
        tool.actions.some((action) => token.id === `${tool.id}/${action.toolName}`)),
  )
}

const flattenFileNodes = (files: AgentFileNode[]): AgentFileNode[] =>
  files.flatMap((file) => (file.children?.length ? flattenFileNodes(file.children) : [file]))

function AgentPromptRosterReferenceIcon({
  token,
  tools,
  getConfiguredToolIcons,
}: {
  token: RosterReferenceToken
  tools: AgentTool[]
  getConfiguredToolIcons: ReturnType<
    typeof useAgentPromptToolIconResolver
  >['getConfiguredToolIcons']
}) {
  if (token.kind === 'cli_tool') {
    return (
      <span
        aria-hidden
        className="i-ri-terminal-box-line size-3.5 shrink-0 text-text-primary-on-surface"
      />
    )
  }

  const providerTool = getProviderToolFromToken(token, tools)
  if (!providerTool || providerTool.kind !== 'provider') return null

  const { icon, iconDark } = getConfiguredToolIcons(providerTool)

  if (icon || iconDark) {
    return (
      <BlockIcon
        className="shrink-0"
        type={BlockEnum.Tool}
        size="xs"
        toolIcon={icon}
        toolIconDark={iconDark}
        toolProviderType={providerTool.providerType}
      />
    )
  }

  return <span aria-hidden className={cn('size-3.5 shrink-0', providerTool.iconClassName)} />
}

function AgentPromptCallAgentIcon({
  candidate,
  name,
}: {
  candidate: AgentPromptCallAgents['candidates'][number]
  name: string
}) {
  const { icon } = useCallAgentPresentation({ id: candidate.agent_id, kind: candidate.kind }, name)
  return (
    <AppIcon
      icon={icon}
      size="xs"
      shape="circle"
      className="size-3.5 text-[11px]"
      fallback={
        candidate.kind === 'external'
          ? { content: '🔗', background: 'var(--color-components-icon-bg-midnight-soft)' }
          : { content: '🤖', background: 'var(--color-components-icon-bg-violet-soft)' }
      }
    />
  )
}

const getLastTextContent = (node: Node): string => {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent ?? ''

  const textParts: string[] = []
  const ownerDocument = node.ownerDocument ?? document
  const walker = ownerDocument.createTreeWalker(
    node,
    ownerDocument.defaultView?.NodeFilter.SHOW_TEXT ?? NodeFilter.SHOW_TEXT,
  )
  let current = walker.nextNode()
  while (current) {
    textParts.push(current.textContent ?? '')
    current = walker.nextNode()
  }

  return textParts.join('')
}

const hasSlashTriggerBoundary = (text: string) => {
  if (!text.endsWith('/')) return false

  const previousCharacter = text.at(-2)
  return previousCharacter === undefined || /\s/.test(previousCharacter)
}

const isSelectionAfterSlash = (rootElement: HTMLElement | null, fallbackValue: string) => {
  if (!rootElement) return hasSlashTriggerBoundary(fallbackValue)

  const selection = rootElement.ownerDocument.getSelection()
  if (!selection || !selection.isCollapsed || selection.rangeCount === 0)
    return hasSlashTriggerBoundary(fallbackValue)

  const anchorNode = selection.anchorNode
  if (!anchorNode || !rootElement.contains(anchorNode)) return false

  if (anchorNode.nodeType === Node.TEXT_NODE)
    return hasSlashTriggerBoundary((anchorNode.textContent ?? '').slice(0, selection.anchorOffset))

  const element = anchorNode as Element
  const previousChild = element.childNodes.item(selection.anchorOffset - 1)
  return previousChild ? hasSlashTriggerBoundary(getLastTextContent(previousChild)) : false
}

/* v8 ignore start -- Lexical selection offsets and DOM range geometry are browser-editor integration glue; user-visible slash insertion behavior is covered by AgentPromptEditor tests. @preserve */
const getNodeOffset = (
  node: LexicalNode,
  anchorNode: LexicalNode,
  anchorOffset: number,
): { found: boolean; offset: number } => {
  if (node.getKey() === anchorNode.getKey()) return { found: true, offset: anchorOffset }

  if (!$isElementNode(node)) return { found: false, offset: node.getTextContent().length }

  let offset = 0
  for (const child of node.getChildren()) {
    const childOffset = getNodeOffset(child, anchorNode, anchorOffset)
    if (childOffset.found) return { found: true, offset: offset + childOffset.offset }

    offset += childOffset.offset
  }

  return { found: false, offset }
}

const getSelectionTextOffset = () => {
  const selection = $getSelection()
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) return null

  const anchor = selection.anchor
  const anchorNode = anchor.getNode()
  const root = $getRoot()
  let offset = 0

  for (const child of root.getChildren()) {
    const childOffset = getNodeOffset(child, anchorNode, anchor.offset)
    if (childOffset.found) return offset + childOffset.offset

    offset += childOffset.offset + 1
  }

  return null
}

const readSlashInsertRange = (): TextRange | null => {
  const offset = getSelectionTextOffset()
  if (!offset) return null

  const value = $getRoot()
    .getChildren()
    .map((node) => node.getTextContent())
    .join('\n')
  if (value[offset - 1] !== '/') return null

  return {
    start: offset - 1,
    end: offset,
  }
}

const selectNodeTextOffset = (node: LexicalNode, textOffset: number): boolean => {
  if ($isTextNode(node)) {
    const offset = Math.max(0, Math.min(textOffset, node.getTextContentSize()))
    node.select(offset, offset)
    return true
  }

  if (!$isElementNode(node)) return false

  const children = node.getChildren()
  let currentOffset = 0

  for (let index = 0; index < children.length; index++) {
    const child = children[index]!
    const childLength = child.getTextContent().length
    if (textOffset > currentOffset + childLength) {
      currentOffset += childLength
      continue
    }

    if ($isElementNode(child) || $isTextNode(child))
      return selectNodeTextOffset(child, textOffset - currentOffset)

    const childSelectionOffset = textOffset <= currentOffset ? index : index + 1
    node.select(childSelectionOffset, childSelectionOffset)
    return true
  }

  node.select(children.length, children.length)
  return true
}

const selectTextOffset = (textOffset: number) => {
  const root = $getRoot()
  let currentOffset = 0

  for (const child of root.getChildren()) {
    const childLength = child.getTextContent().length
    if (textOffset <= currentOffset + childLength) {
      selectNodeTextOffset(child, textOffset - currentOffset)
      return
    }

    currentOffset += childLength + 1
  }

  root.selectEnd()
}

type SelectionRestoreRequest = {
  id: number
  offset: number
}

type SlashMenuPosition = {
  left: number
  top: number
  containerWidth: number
}

const slashMenuViewportPadding = 8
const slashMenuMainWidth = 200
const slashMenuSubmenuWidth = 360
const agentPromptSlashMenuId = 'agent-configure-prompt-slash-menu'
const promptToolbarActionClassName =
  'flex shrink-0 items-center gap-px rounded-md py-1 ps-1.25 pe-0.75 system-xs-medium whitespace-nowrap hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid'

const getRangeRect = (range: Range) => {
  const rects = range.getClientRects()
  if (rects.length) return rects[rects.length - 1]!

  return range.getBoundingClientRect()
}

const getLastTextNode = (node: Node): Text | null => {
  if (node.nodeType === Node.TEXT_NODE) return node as Text

  for (let index = node.childNodes.length - 1; index >= 0; index--) {
    const textNode = getLastTextNode(node.childNodes.item(index))
    if (textNode) return textNode
  }

  return null
}

const getSlashAnchorRange = (selection: Selection, editorElement: HTMLElement) => {
  const anchorNode = selection.anchorNode
  if (!anchorNode || !editorElement.contains(anchorNode)) return null

  const ownerDocument = editorElement.ownerDocument

  if (anchorNode.nodeType === Node.TEXT_NODE) {
    const text = anchorNode.textContent ?? ''
    if (selection.anchorOffset > 0 && text[selection.anchorOffset - 1] === '/') {
      const range = ownerDocument.createRange()
      range.setStart(anchorNode, selection.anchorOffset - 1)
      range.setEnd(anchorNode, selection.anchorOffset)
      return range
    }
  }

  if (anchorNode.nodeType !== Node.ELEMENT_NODE) return null

  const previousChild = anchorNode.childNodes.item(selection.anchorOffset - 1)
  if (!previousChild) return null

  const textNode = getLastTextNode(previousChild)
  const text = textNode?.textContent ?? ''
  if (!textNode || !text.endsWith('/')) return null

  const range = ownerDocument.createRange()
  range.setStart(textNode, text.length - 1)
  range.setEnd(textNode, text.length)
  return range
}

const getSlashMenuPosition = (
  rootElement: HTMLElement,
  editorElement: HTMLElement,
): SlashMenuPosition | null => {
  const selection = editorElement.ownerDocument.getSelection()
  if (!selection || !selection.isCollapsed || selection.rangeCount === 0) return null

  const anchorNode = selection.anchorNode
  if (!anchorNode || !editorElement.contains(anchorNode)) return null

  const slashRange = getSlashAnchorRange(selection, editorElement)
  const caretRange = selection.getRangeAt(0).cloneRange()
  const rect = slashRange ? getRangeRect(slashRange) : getRangeRect(caretRange)

  if (!rect || (rect.top === 0 && rect.left === 0 && rect.width === 0 && rect.height === 0)) {
    const editorRect = editorElement.getBoundingClientRect()
    const rootRect = rootElement.getBoundingClientRect()

    return {
      left: editorRect.left - rootRect.left + slashMenuViewportPadding,
      top: editorRect.top - rootRect.top + 24,
      containerWidth: rootRect.width,
    }
  }

  const editorRect = editorElement.getBoundingClientRect()
  if (!rect || rect.bottom < editorRect.top || rect.top > editorRect.bottom) return null

  const rootRect = rootElement.getBoundingClientRect()

  return {
    left: rect.right - rootRect.left,
    top: rect.bottom - rootRect.top + 4,
    containerWidth: rootRect.width,
  }
}

const getSlashMenuLeft = (position: SlashMenuPosition, width: number) => {
  const maxLeft = Math.max(
    slashMenuViewportPadding,
    position.containerWidth - width - slashMenuViewportPadding,
  )

  return Math.max(slashMenuViewportPadding, Math.min(position.left, maxLeft))
}
/* v8 ignore stop */

function AgentPromptSelectionBridge({
  restoreRequest,
  onSlashRangeChange,
}: {
  restoreRequest: SelectionRestoreRequest | null
  onSlashRangeChange: (range: TextRange | null) => void
}) {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    const updateSlashRange = () => {
      editor.getEditorState().read(() => {
        onSlashRangeChange(readSlashInsertRange())
      })

      return false
    }

    updateSlashRange()

    return mergeRegister(
      editor.registerCommand(SELECTION_CHANGE_COMMAND, updateSlashRange, COMMAND_PRIORITY_LOW),
      editor.registerUpdateListener(({ editorState }) => {
        editorState.read(() => {
          onSlashRangeChange(readSlashInsertRange())
        })
      }),
    )
  }, [editor, onSlashRangeChange])

  useEffect(() => {
    if (!restoreRequest) return

    editor.focus(() => {
      editor.update(() => {
        selectTextOffset(restoreRequest.offset)
      })
    })
  }, [editor, restoreRequest])

  return null
}

export function AgentPromptEditor({
  callAgents,
}: {
  callAgents?: AgentPromptCallAgents & { canReadReferences: boolean }
} = {}) {
  const collaboration = useAgentCollaborationContext()
  const { t } = useTranslation(['agentV2', 'workflowAgent'])
  const readOnly = useAgentOrchestrateReadOnly()
  const callAgentCandidates = callAgents?.candidates
  const { data: references } = useCallAgentReferences(
    callAgents?.canReadReferences && callAgents.candidates.length ? callAgents.agentId : undefined,
  )
  const { data: enableSkill } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.enable_skill,
    }),
  )
  const [value, setValue] = useAtom(agentComposerPromptAtom)
  const promptStore = useStore()
  const { skills: embeddedSkills } = useAgentConfigSkills()
  const workspaceSkillBindingsQuery = useAgentWorkspaceSkillBindings()
  const skills = useMemo<AgentSkill[]>(() => {
    const workspaceSkills = workspaceSkillBindingsQuery.data?.data ?? []
    const workspaceSkillNames = new Set(workspaceSkills.map((skill) => skill.name))

    return [
      ...workspaceSkills.map((skill) => ({
        id: skill.name,
        name: skill.display_name || skill.name,
        description: skill.description,
      })),
      ...embeddedSkills.filter((skill) => !workspaceSkillNames.has(skill.name)),
    ]
  }, [embeddedSkills, workspaceSkillBindingsQuery.data?.data])
  const { files } = useAgentConfigFiles()
  const tools = useAtomValue(agentComposerToolsAtom)
  const addProviderTools = useSetAtom(addProviderToolsAtom)
  const { getConfiguredToolIcons } = useAgentPromptToolIconResolver()
  const retrievals = useAtomValue(agentComposerKnowledgeRetrievalsAtom)
  const knowledgeEnabled = useAtomValue(agentKnowledgeFsEnabledAtom)
  const addActions = useAgentOrchestrateAddActions()

  const promptPlaceholder = (
    <AgentPromptPlaceholder
      text={t(($) => $['agentDetail.configure.prompt.placeholder'])}
      insertLabel={t(($) => $['agentDetail.configure.prompt.insert.label']).toLocaleLowerCase()}
    />
  )
  const { copied, copy } = useClipboard({
    timeout: 2000,
    onCopyError: () => {
      toast.error(t(($) => $['agentDetail.configure.prompt.copyFailed']))
    },
  })
  const [slashMenuView, setSlashMenuView] = useState<SlashMenuView>('main')
  const [isSlashMenuOpen, setIsSlashMenuOpen] = useState(false)
  const [isAgentPickerOpen, setIsAgentPickerOpen] = useState(false)
  const agentPickerId = useId()
  const agentMentionActionsRef = useRef<AgentPromptMentionActions>(null)
  const canMentionAgents = !readOnly && !!callAgents?.onAdd
  const [slashMenuPosition, setSlashMenuPosition] = useState<SlashMenuPosition | null>(null)
  const [selectionRestoreRequest, setSelectionRestoreRequest] =
    useState<SelectionRestoreRequest | null>(null)

  const positioningRootRef = useRef<HTMLDivElement>(null)
  const promptEditorHostRef = useRef<HTMLDivElement>(null)
  const slashMenuElementRef = useRef<HTMLDivElement>(null)
  const slashMenuLiveRegionRef = useRef<HTMLSpanElement>(null)

  const pendingSlashInsertRangeRef = useRef<TextRange | null>(null)
  const shouldFocusSlashMenuRef = useRef(false)
  const shouldKeepEditorFocusRef = useRef(false)
  const activeSlashMenuItemIndexRef = useRef(-1)
  const parentSlashMenuItemIndexRef = useRef(-1)
  const handledEditorMenuKeyRef = useRef(false)
  const slashMenuSyncFrameIdRef = useRef<number | null>(null)
  const slashMenuSyncOwnerWindowRef = useRef<Window | null>(null)
  const selectionRestoreRequestIdRef = useRef(0)
  const configuredReferenceIds = useMemo(() => {
    const skillIds = new Set<string>()
    skills.forEach((skill) => {
      skillIds.add(skill.id)
      skillIds.add(encodeURIComponent(skill.id))
      if (skill.skillMdKey) {
        skillIds.add(skill.skillMdKey)
        skillIds.add(encodeURIComponent(skill.skillMdKey))
      }
    })

    const fileIds = new Set<string>()
    flattenFileNodes(files).forEach((file) => {
      fileIds.add(file.id)
      fileIds.add(encodeURIComponent(file.id))
      if (file.driveKey) {
        fileIds.add(file.driveKey)
        fileIds.add(encodeURIComponent(file.driveKey))
      }
    })

    return {
      skills: skillIds,
      files: fileIds,
      knowledge: new Set(retrievals.map((retrieval) => retrieval.id)),
      cliTools: new Set(tools.flatMap((tool) => (tool.kind === 'cli' ? [tool.id] : []))),
    }
  }, [files, retrievals, skills, tools])

  const handleCopyPrompt = useCallback(() => {
    void copy(value)
  }, [copy, value])

  const closeSlashMenu = useCallback(() => {
    setIsSlashMenuOpen(false)
    setSlashMenuPosition(null)
    if (slashMenuLiveRegionRef.current) slashMenuLiveRegionRef.current.textContent = ''
    setSlashMenuView('main')
    shouldFocusSlashMenuRef.current = false
    shouldKeepEditorFocusRef.current = false
    activeSlashMenuItemIndexRef.current = -1
    parentSlashMenuItemIndexRef.current = -1
    handledEditorMenuKeyRef.current = false
  }, [])

  const handleAgentPickerOpenChange = useCallback(
    (open: boolean) => {
      setIsAgentPickerOpen(open)
      if (open) closeSlashMenu()
    },
    [closeSlashMenu],
  )

  const updateSlashMenuPosition = useCallback(() => {
    const rootElement = positioningRootRef.current
    const editorElement = promptEditorHostRef.current
    if (!rootElement || !editorElement) return

    const position = getSlashMenuPosition(rootElement, editorElement)
    if (!position) return

    setSlashMenuPosition(position)
  }, [])

  const openSlashMenu = useCallback(
    (options: { autoFocus: boolean }) => {
      shouldFocusSlashMenuRef.current = options.autoFocus
      shouldKeepEditorFocusRef.current = !options.autoFocus
      activeSlashMenuItemIndexRef.current = options.autoFocus ? 0 : -1
      parentSlashMenuItemIndexRef.current = -1
      if (slashMenuLiveRegionRef.current) slashMenuLiveRegionRef.current.textContent = ''
      setSlashMenuView('main')
      updateSlashMenuPosition()
      setIsSlashMenuOpen(true)
    },
    [updateSlashMenuPosition],
  )

  const syncSlashMenuWithSelection = useCallback(() => {
    if (readOnly) return

    if (isSelectionAfterSlash(promptEditorHostRef.current, value)) {
      updateSlashMenuPosition()
      openSlashMenu({ autoFocus: false })
    } else {
      pendingSlashInsertRangeRef.current = null
      closeSlashMenu()
    }
  }, [closeSlashMenu, openSlashMenu, readOnly, updateSlashMenuPosition, value])

  const scheduleSlashMenuSync = useCallback(() => {
    const ownerWindow = promptEditorHostRef.current?.ownerDocument.defaultView ?? window
    if (slashMenuSyncFrameIdRef.current !== null)
      (slashMenuSyncOwnerWindowRef.current ?? ownerWindow).cancelAnimationFrame(
        slashMenuSyncFrameIdRef.current,
      )

    slashMenuSyncOwnerWindowRef.current = ownerWindow
    slashMenuSyncFrameIdRef.current = ownerWindow.requestAnimationFrame(() => {
      slashMenuSyncFrameIdRef.current = null
      slashMenuSyncOwnerWindowRef.current = null
      syncSlashMenuWithSelection()
    })
  }, [syncSlashMenuWithSelection])

  useEffect(() => {
    return () => {
      if (slashMenuSyncFrameIdRef.current !== null)
        (slashMenuSyncOwnerWindowRef.current ?? window).cancelAnimationFrame(
          slashMenuSyncFrameIdRef.current,
        )
    }
  }, [])

  const handleSlashRangeChange = useCallback((range: TextRange | null) => {
    if (range) pendingSlashInsertRangeRef.current = range
  }, [])

  const focusPromptEditor = useCallback(() => {
    const editable = promptEditorHostRef.current?.querySelector<HTMLElement>(
      '[contenteditable="true"], [role="textbox"]',
    )
    editable?.focus({ preventScroll: true })
  }, [])

  const getSlashMenuItems = useCallback(
    () =>
      Array.from(
        slashMenuElementRef.current?.querySelectorAll<HTMLElement>(
          '[data-agent-prompt-menu-item]',
        ) ?? [],
      ).filter(
        (item) => !item.hasAttribute('disabled') && item.getAttribute('aria-disabled') !== 'true',
      ),
    [],
  )

  const setActiveSlashMenuItem = useCallback((menuItems: HTMLElement[], index: number) => {
    activeSlashMenuItemIndexRef.current = index
    menuItems.forEach((item, itemIndex) => {
      item.toggleAttribute('data-agent-prompt-menu-active', itemIndex === index)
    })
    const announcement =
      index >= 0 ? (menuItems[index]?.textContent?.replace(/\s+/g, ' ').trim() ?? '') : ''
    if (
      slashMenuLiveRegionRef.current &&
      slashMenuLiveRegionRef.current.textContent !== announcement
    )
      slashMenuLiveRegionRef.current.textContent = announcement
  }, [])

  const activateSlashMenuItem = useCallback(
    (item: HTMLElement | undefined) => {
      if (!item) return

      if (item.hasAttribute('data-agent-prompt-menu-category')) {
        const itemIndex = getSlashMenuItems().indexOf(item)
        parentSlashMenuItemIndexRef.current =
          itemIndex >= 0 ? itemIndex : Math.max(0, activeSlashMenuItemIndexRef.current)
        activeSlashMenuItemIndexRef.current = 0
      }

      item.click()
    },
    [getSlashMenuItems],
  )

  const returnToSlashMenuMain = useCallback(() => {
    activeSlashMenuItemIndexRef.current = Math.max(0, parentSlashMenuItemIndexRef.current)
    setSlashMenuView('main')
  }, [])

  const handleEditorKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    handledEditorMenuKeyRef.current = false

    if (readOnly || event.nativeEvent.isComposing) return

    if (event.key === 'Escape' && isSlashMenuOpen) {
      event.preventDefault()
      handledEditorMenuKeyRef.current = true
      closeSlashMenu()
      return
    }

    if (!isSlashMenuOpen) return

    const menuItems = getSlashMenuItems()
    if (!menuItems.length) return

    if (event.key === 'ArrowLeft' && slashMenuView !== 'main') {
      event.preventDefault()
      event.stopPropagation()
      handledEditorMenuKeyRef.current = true
      returnToSlashMenuMain()
      return
    }

    if (event.key === 'ArrowRight' && activeSlashMenuItemIndexRef.current >= 0) {
      const activeItem = menuItems[activeSlashMenuItemIndexRef.current]
      if (
        !activeItem?.hasAttribute('data-agent-prompt-menu-category') &&
        !activeItem?.hasAttribute('aria-expanded')
      )
        return

      event.preventDefault()
      event.stopPropagation()
      handledEditorMenuKeyRef.current = true
      activateSlashMenuItem(activeItem)
      return
    }

    if ((event.key === 'Enter' || event.key === ' ') && activeSlashMenuItemIndexRef.current >= 0) {
      const activeItem = menuItems[activeSlashMenuItemIndexRef.current]
      event.preventDefault()
      event.stopPropagation()
      handledEditorMenuKeyRef.current = true
      activateSlashMenuItem(activeItem)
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
    handledEditorMenuKeyRef.current = true

    if (event.key === 'Home') {
      setActiveSlashMenuItem(menuItems, 0)
      return
    }

    if (event.key === 'End') {
      setActiveSlashMenuItem(menuItems, menuItems.length - 1)
      return
    }

    const activeIndex = activeSlashMenuItemIndexRef.current
    const nextIndex =
      activeIndex === -1
        ? event.key === 'ArrowUp'
          ? menuItems.length - 1
          : 0
        : (activeIndex + (event.key === 'ArrowDown' ? 1 : -1) + menuItems.length) % menuItems.length

    setActiveSlashMenuItem(menuItems, nextIndex)
  }

  const handleEditorKeyUp = () => {
    if (handledEditorMenuKeyRef.current) {
      handledEditorMenuKeyRef.current = false
      return
    }

    scheduleSlashMenuSync()
  }

  const handleEditorPointerUp = (event: ReactPointerEvent<HTMLDivElement>) => {
    const target = event.target
    if (target instanceof Element && target.closest('[data-agent-prompt-toolbar]')) {
      return
    }

    scheduleSlashMenuSync()
  }

  const handleSlashMenuPointerDownCapture = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (shouldKeepEditorFocusRef.current) event.preventDefault()
  }

  const handleSlashMenuMouseDownCapture = (event: MouseEvent<HTMLDivElement>) => {
    if (shouldKeepEditorFocusRef.current) event.preventDefault()
  }

  const handleRootPointerDown = (event: MouseEvent<HTMLDivElement>) => {
    const target = event.target
    if (!(target instanceof Node)) return

    if (promptEditorHostRef.current?.contains(target)) return

    if (
      target instanceof Element &&
      (target.closest('[data-agent-prompt-slash-menu]') ||
        target.closest('[data-agent-prompt-toolbar]'))
    ) {
      return
    }

    closeSlashMenu()
  }

  const handleSlashSelect = (token: string) => {
    const currentValue = promptStore.get(agentComposerPromptAtom)
    const slashRange = pendingSlashInsertRangeRef.current
    let insertionResult
    if (slashRange) {
      insertionResult = insertTokenAtTextRange(currentValue, slashRange, token)
    } else {
      const nextValue = replaceTrailingSlashWithToken(currentValue, token)
      insertionResult = {
        value: nextValue,
        cursorOffset: nextValue.length,
      }
    }
    setValue(insertionResult.value)
    pendingSlashInsertRangeRef.current = null
    selectionRestoreRequestIdRef.current += 1
    setSelectionRestoreRequest({
      id: selectionRestoreRequestIdRef.current,
      offset: insertionResult.cursorOffset,
    })
    closeSlashMenu()
  }

  const handleInsertSlash = () => {
    setValue(`${value}/`)
    openSlashMenu({ autoFocus: true })
  }

  const renderRosterReferenceIcon = useCallback(
    (token: RosterReferenceToken) => {
      if (token.kind === 'agent') {
        const candidate = callAgentCandidates?.find(
          ({ agent_id }) => agent_id.toLowerCase() === token.id,
        )
        return candidate && <AgentPromptCallAgentIcon candidate={candidate} name={token.label} />
      }

      if (!ENABLE_AGENT_CLI_TOOLS && token.kind === 'cli_tool') return null

      if (token.kind !== 'tool' && token.kind !== 'tool-all' && token.kind !== 'cli_tool')
        return null

      if (
        (token.kind === 'tool' || token.kind === 'tool-all') &&
        !getProviderToolFromToken(token, tools)
      )
        return null

      return (
        <AgentPromptRosterReferenceIcon
          token={token}
          tools={tools}
          getConfiguredToolIcons={getConfiguredToolIcons}
        />
      )
    },
    [callAgentCandidates, getConfiguredToolIcons, tools],
  )

  const getRosterReferenceLabel = useCallback(
    (token: RosterReferenceToken) => {
      if (token.kind !== 'skill') return undefined

      return skills.find((skill) =>
        [skill.id, skill.skillMdKey].some(
          (id) => id !== undefined && (id === token.id || encodeURIComponent(id) === token.id),
        ),
      )?.name
    },
    [skills],
  )

  const getRosterReferenceWarning = useCallback(
    (token: RosterReferenceToken) => {
      if (token.kind === 'agent') {
        if (!callAgentCandidates) return undefined
        const candidate = callAgentCandidates.find(
          ({ agent_id }) => agent_id.toLowerCase() === token.id,
        )
        if (!candidate) return t(($) => $['agentDetail.configure.prompt.agentNotInCallAgents'])
        const reference = references?.items.find(
          ({ target }) => target.kind === candidate.kind && target.id.toLowerCase() === token.id,
        )
        if (reference?.state === 'disabled')
          return t(($) => $['agentDetail.configure.prompt.agentDisabled'])
        if (reference && reference.state !== 'available')
          return t(($) => $['agentDetail.access.status.unavailable'])
        return undefined
      }

      const warning = t(($) => $['agentDetail.configure.prompt.referenceMissing'], {
        name: token.label,
      })

      if (token.kind === 'skill')
        return configuredReferenceIds.skills.has(token.id) ? undefined : warning

      if (token.kind === 'file')
        return configuredReferenceIds.files.has(token.id) ? undefined : warning

      if (token.kind === 'knowledge')
        return configuredReferenceIds.knowledge.has(token.id) ? undefined : warning

      if (token.kind === 'cli_tool')
        return ENABLE_AGENT_CLI_TOOLS && configuredReferenceIds.cliTools.has(token.id)
          ? undefined
          : warning

      if (token.kind === 'tool' || token.kind === 'tool-all')
        return getProviderToolFromToken(token, tools) ? undefined : warning
    },
    [callAgentCandidates, configuredReferenceIds, references, t, tools],
  )

  useLayoutEffect(() => {
    if (!isSlashMenuOpen) return

    const rootElement = positioningRootRef.current
    if (!rootElement) return
    const ownerDocument = rootElement.ownerDocument

    const handlePointerDown = (event: PointerEvent) => {
      const target = event.target
      if (!(target instanceof Node)) return

      if (target instanceof Element && target.closest('[data-agent-prompt-slash-menu]')) {
        return
      }

      if (!rootElement.contains(target)) closeSlashMenu()
    }

    const handleFocusIn = (event: FocusEvent) => {
      const target = event.target
      if (target instanceof Node && !rootElement.contains(target)) closeSlashMenu()
    }

    ownerDocument.addEventListener('pointerdown', handlePointerDown)
    ownerDocument.addEventListener('focusin', handleFocusIn)
    return () => {
      ownerDocument.removeEventListener('pointerdown', handlePointerDown)
      ownerDocument.removeEventListener('focusin', handleFocusIn)
    }
  }, [closeSlashMenu, isSlashMenuOpen])

  useEffect(() => {
    if (!isSlashMenuOpen) return

    const menuElement = slashMenuElementRef.current
    if (!menuElement) return

    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.isComposing) return

      const activeElement = menuElement.ownerDocument.activeElement
      if (!menuElement.contains(activeElement)) return

      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        closeSlashMenu()
        focusPromptEditor()
        return
      }

      if (event.key === 'ArrowLeft' && slashMenuView !== 'main') {
        event.preventDefault()
        event.stopPropagation()
        returnToSlashMenuMain()
        return
      }

      const menuItems = getSlashMenuItems()
      if (!menuItems.length) return

      const currentIndex = menuItems.findIndex((item) => item === activeElement)

      if (event.key === 'ArrowRight') {
        const currentItem = menuItems[currentIndex]
        if (
          currentItem?.hasAttribute('data-agent-prompt-menu-category') ||
          currentItem?.hasAttribute('aria-expanded')
        ) {
          event.preventDefault()
          event.stopPropagation()
          activateSlashMenuItem(currentItem)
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

      if (event.key === 'Home') {
        setActiveSlashMenuItem(menuItems, 0)
        menuItems[0]?.focus()
        return
      }

      if (event.key === 'End') {
        setActiveSlashMenuItem(menuItems, menuItems.length - 1)
        menuItems[menuItems.length - 1]?.focus()
        return
      }

      const direction = event.key === 'ArrowDown' ? 1 : -1
      const nextIndex =
        currentIndex === -1
          ? direction === 1
            ? 0
            : menuItems.length - 1
          : (currentIndex + direction + menuItems.length) % menuItems.length

      setActiveSlashMenuItem(menuItems, nextIndex)
      menuItems[nextIndex]?.focus()
    }

    menuElement.addEventListener('keydown', handleKeyDown)
    return () => {
      menuElement.removeEventListener('keydown', handleKeyDown)
    }
  }, [
    activateSlashMenuItem,
    closeSlashMenu,
    focusPromptEditor,
    getSlashMenuItems,
    isSlashMenuOpen,
    returnToSlashMenuMain,
    setActiveSlashMenuItem,
    slashMenuView,
  ])

  useLayoutEffect(() => {
    if (!isSlashMenuOpen) return

    const menuItems = getSlashMenuItems()
    if (!menuItems.length) return

    if (shouldKeepEditorFocusRef.current) {
      const activeIndex =
        activeSlashMenuItemIndexRef.current < 0
          ? -1
          : Math.min(activeSlashMenuItemIndexRef.current, menuItems.length - 1)
      setActiveSlashMenuItem(menuItems, activeIndex)
      return
    }

    if (!shouldFocusSlashMenuRef.current && slashMenuView === 'main') return

    shouldFocusSlashMenuRef.current = true
    const activeIndex =
      activeSlashMenuItemIndexRef.current < 0
        ? 0
        : Math.min(activeSlashMenuItemIndexRef.current, menuItems.length - 1)
    setActiveSlashMenuItem(menuItems, activeIndex)
    menuItems[activeIndex]?.focus({ preventScroll: true })
  }, [getSlashMenuItems, isSlashMenuOpen, setActiveSlashMenuItem, slashMenuView])

  const slashMenuCategories: SlashMenuCategory[] = [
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
  const handleOpenSlashMenuCategory = (view: Exclude<SlashMenuView, 'main'>) => {
    parentSlashMenuItemIndexRef.current = Math.max(
      0,
      slashMenuCategories.findIndex((category) => category.key === view),
    )
    activeSlashMenuItemIndexRef.current = 0
    setSlashMenuView(view)
  }
  const slashMenuWidth = slashMenuView === 'main' ? slashMenuMainWidth : slashMenuSubmenuWidth
  const slashMenu =
    !readOnly && isSlashMenuOpen ? (
      <div
        id={agentPromptSlashMenuId}
        ref={slashMenuElementRef}
        data-agent-prompt-slash-menu
        role="dialog"
        aria-label={t(($) => $['agentDetail.configure.prompt.insert.label'])}
        tabIndex={-1}
        className="absolute z-30"
        onPointerDownCapture={handleSlashMenuPointerDownCapture}
        onMouseDownCapture={handleSlashMenuMouseDownCapture}
        style={{
          left: slashMenuPosition
            ? `${getSlashMenuLeft(slashMenuPosition, slashMenuWidth)}px`
            : '12px',
          top: slashMenuPosition ? `${slashMenuPosition.top}px` : '36px',
        }}
      >
        <AgentPromptSlashMenu
          view={slashMenuView}
          categories={slashMenuCategories}
          skills={skills}
          files={files}
          configuredTools={tools}
          onAddProviderTools={addProviderTools}
          onAddCliTool={addActions.cli}
          onAddFile={addActions.files}
          onAddKnowledge={addActions.knowledge}
          onAddSkill={addActions.skills}
          canAddWorkspaceSkill={enableSkill === true}
          knowledgeRetrievals={getVisibleKnowledgeRetrievals(retrievals, knowledgeEnabled)}
          onBack={returnToSlashMenuMain}
          onOpenCategory={handleOpenSlashMenuCategory}
          onInsertToken={handleSlashSelect}
        />
      </div>
    ) : null

  return (
    <section className="flex flex-col gap-1 py-3" aria-labelledby="agent-configure-prompt-label">
      <div className="flex items-center gap-2">
        <div className="flex min-h-6 min-w-0 flex-1 items-center gap-0.5">
          <h3
            id="agent-configure-prompt-label"
            className="truncate system-sm-semibold-uppercase text-text-secondary"
          >
            {t(($) => $['agentDetail.configure.prompt.label'])}
          </h3>
          <Infotip>
            <InfotipTrigger aria-labelledby="agent-configure-prompt-label" />
            <InfotipContent aria-labelledby="agent-configure-prompt-label" className="max-w-64">
              <AgentConfigureTipContent type="prompt" />
            </InfotipContent>
          </Infotip>
        </div>
        <AgentCollaborators section="prompt" />
        <Tooltip>
          <TooltipTrigger
            closeOnClick={false}
            render={
              <IconButton
                aria-label={
                  copied
                    ? t(($) => $['agentDetail.configure.prompt.copied'])
                    : t(($) => $['agentDetail.configure.prompt.copy'])
                }
                className="shrink-0"
                onClick={handleCopyPrompt}
              >
                <span
                  aria-hidden
                  className={copied ? 'i-ri-check-line size-4' : 'i-ri-clipboard-line size-4'}
                />
              </IconButton>
            }
          />
          <TooltipContent>
            {copied
              ? t(($) => $['agentDetail.configure.prompt.copied'])
              : t(($) => $['agentDetail.configure.prompt.copy'])}
          </TooltipContent>
        </Tooltip>
      </div>

      <div
        ref={positioningRootRef}
        className="relative"
        onPointerDownCapture={handleRootPointerDown}
      >
        <div
          className={cn(
            'group min-h-28 overflow-hidden rounded-[10px] border-[1.5px] border-transparent bg-components-input-bg-normal pt-1 focus-within:border-components-input-border-active-prompt-1 focus-within:bg-components-input-bg-active focus-within:shadow-xs focus-within:shadow-shadow-shadow-3',
            canMentionAgents &&
              isAgentPickerOpen &&
              'border-components-input-border-active-prompt-1 bg-components-input-bg-active shadow-xs shadow-shadow-shadow-3',
          )}
          onKeyDownCapture={handleEditorKeyDown}
          onKeyUpCapture={handleEditorKeyUp}
          onPointerUpCapture={handleEditorPointerUp}
        >
          <div ref={promptEditorHostRef} className="min-h-26 overflow-y-auto px-3 pt-0.5">
            <PromptEditor
              instanceId="agent-configure-prompt-editor"
              aria-controls={
                canMentionAgents && isAgentPickerOpen
                  ? agentPickerId
                  : isSlashMenuOpen
                    ? agentPromptSlashMenuId
                    : undefined
              }
              aria-haspopup="dialog"
              aria-labelledby="agent-configure-prompt-label"
              compact
              wrapperClassName="min-h-26"
              className={cn('min-h-26 text-text-primary', readOnly && 'cursor-not-allowed')}
              placeholder={promptPlaceholder}
              placeholderClassName="top-0! truncate"
              editable={!readOnly}
              value={value}
              onChange={collaboration?.enabled ? undefined : setValue}
              variableBlock={{
                show: true,
              }}
              rosterReferenceBlock={{
                show: true,
                getLabel: getRosterReferenceLabel,
                renderIcon: renderRosterReferenceIcon,
                getWarning: getRosterReferenceWarning,
              }}
              disableSlashPicker
              disableBracePicker
            >
              <AgentPromptPresence enabled={!readOnly} />
              <AgentPromptSelectionBridge
                restoreRequest={selectionRestoreRequest}
                onSlashRangeChange={handleSlashRangeChange}
              />
              {!readOnly && callAgents?.onAdd && (
                <AgentPromptMentions
                  ref={agentMentionActionsRef}
                  agentId={callAgents.agentId}
                  candidates={callAgents.candidates}
                  onAdd={callAgents.onAdd}
                  pickerId={agentPickerId}
                  onPickerOpenChange={handleAgentPickerOpenChange}
                />
              )}
            </PromptEditor>
            <span ref={slashMenuLiveRegionRef} className="sr-only" aria-live="polite" />
          </div>
          {!readOnly && (
            <div
              data-agent-prompt-toolbar
              className={cn(
                'flex h-8 shrink-0 items-center justify-between px-3 text-text-tertiary opacity-0 transition-opacity group-focus-within:opacity-100',
                canMentionAgents && isAgentPickerOpen && 'opacity-100',
              )}
            >
              <div className="flex min-w-0 items-center gap-1">
                <button
                  type="button"
                  aria-haspopup="dialog"
                  aria-expanded={isSlashMenuOpen}
                  aria-controls={isSlashMenuOpen ? agentPromptSlashMenuId : undefined}
                  className={promptToolbarActionClassName}
                  onClick={handleInsertSlash}
                >
                  <span aria-hidden className="i-ri-slash-commands-2 size-3.5" />
                  <span className="px-0.75">
                    {t(($) => $['agentDetail.configure.prompt.insert.label'])}
                  </span>
                </button>
                {canMentionAgents && (
                  <button
                    type="button"
                    aria-haspopup="dialog"
                    aria-expanded={isAgentPickerOpen}
                    aria-controls={isAgentPickerOpen ? agentPickerId : undefined}
                    className={promptToolbarActionClassName}
                    onClick={() => agentMentionActionsRef.current?.insertMention()}
                  >
                    <span aria-hidden className="i-ri-at-line size-3.5" />
                    <span className="px-0.75">
                      {t(($) => $['nodes.agent.task.mention'], { ns: 'workflowAgent' })}
                    </span>
                  </button>
                )}
              </div>
              <div className="rounded-sm border border-divider-regular bg-background-default px-1 system-2xs-regular text-text-tertiary">
                {value.length}
              </div>
            </div>
          )}
        </div>

        {slashMenu}
      </div>
    </section>
  )
}

export function AgentTemplatePromptEditor() {
  const { t } = useTranslation(['agentV2'])
  const labelId = useId()
  const value = useAtomValue(agentComposerPromptAtom)
  const tools = useAtomValue(agentComposerToolsAtom)
  const providerTypes = new Set(
    tools.filter((tool) => tool.kind === 'provider').map((tool) => tool.providerType),
  )
  const { getConfiguredToolIcons } = useAgentPromptToolIconResolver(providerTypes)

  return (
    <section className="flex flex-col gap-1 py-3" aria-labelledby={labelId}>
      <div className="flex items-center gap-0.5">
        <h3 id={labelId} className="system-sm-semibold-uppercase text-text-secondary">
          {t(($) => $['agentDetail.configure.prompt.label'])}
        </h3>
        <Infotip>
          <InfotipTrigger aria-labelledby={labelId} />
          <InfotipContent aria-labelledby={labelId} className="max-w-64">
            <AgentConfigureTipContent type="prompt" />
          </InfotipContent>
        </Infotip>
      </div>
      <PromptEditor
        instanceId="agent-template-prompt"
        aria-labelledby={labelId}
        compact
        editable={false}
        value={value}
        variableBlock={{ show: true }}
        rosterReferenceBlock={{
          show: true,
          renderIcon: (token) => {
            if (!getProviderToolFromToken(token, tools)) return null

            return (
              <AgentPromptRosterReferenceIcon
                token={token}
                tools={tools}
                getConfiguredToolIcons={getConfiguredToolIcons}
              />
            )
          },
        }}
        disableSlashPicker
        disableBracePicker
        wrapperClassName="rounded-[10px] bg-components-input-bg-normal px-3 pt-2 pb-9"
        className="min-h-26 text-text-primary"
      />
    </section>
  )
}
