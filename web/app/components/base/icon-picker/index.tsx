import type { DialogActions, DialogTriggerProps } from '@langgenius/dify-ui/dialog'
import type { ComponentProps, ReactNode, RefCallback } from 'react'
import type { ImageIconInputValue } from './image-input'
import type { FaceStyles } from '@/app/components/base/agent-faces/face-icon-editor'
import type { AgentFaceId } from '@/app/components/base/agent-faces/faces'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { mergeProps } from '@langgenius/dify-ui/merge-props'
import { Tabs, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useMutation } from '@tanstack/react-query'
import { cva } from 'class-variance-authority'
import { createContext, use, useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FaceIconEditor } from '@/app/components/base/agent-faces/face-icon-editor'
import {
  formatAgentFaceIcon,
  getAgentFaceByIcon,
  getAgentFaceById,
  isAgentFaceIcon,
} from '@/app/components/base/agent-faces/faces'
import {
  DEFAULT_FACE_SURFACE,
  formatFaceBackground,
  parseFaceBackground,
} from '@/app/components/base/agent-faces/palette'
import { pickAntiCollisionAgentFace } from '@/app/components/base/agent-faces/selection'
import AppIcon from '@/app/components/base/app-icon'
import { DISABLE_UPLOAD_IMAGE_AS_ICON } from '@/config'
import { usePrefetchOnIntent } from '@/hooks/use-prefetch-on-intent'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { resolveEmoji } from '@/utils/emoji'
import { emojiCatalogOptions } from './emoji-data'
import { EmojiIconEditor } from './emoji-icon-editor'
import { defaultEmojiBackground, getRandomEmoji, getRandomEmojiBackground } from './emoji-styles'
import getCroppedImg from './image-crop'
import { ImageIconInput } from './image-input'
import { addRecentEmoji, useRecentEmojis } from './recent-emojis'

export type EmojiIcon = {
  type: 'emoji'
  icon: string
  background: string
}

type ImageIcon = {
  type: 'image'
  fileId: string
  url: string
}

export type IconPickerValue = EmojiIcon | ImageIcon

/** The committed icon. A link is display-only: the picker shows it and never returns one. */
export type IconPickerInputValue =
  | (Omit<EmojiIcon, 'background'> & { background?: EmojiIcon['background'] | null })
  | ImageIcon
  | { type: 'link'; url: string }

type IconPickerProps = {
  /** Committed icon; changes while open do not replace the popup draft. */
  value?: IconPickerInputValue
  /** Receives the confirmed value after any image upload; does not await consumer persistence. */
  onValueChange: (value: IconPickerValue) => void
  children: ReactNode
}

type IconPickerContextValue = Omit<IconPickerProps, 'children'> & {
  open: boolean
  close: () => void
}

const IconPickerContext = createContext<IconPickerContextValue | null>(null)

function useIconPicker(part: string) {
  const context = use(IconPickerContext)
  if (!context) throw new Error(`${part} must be used within IconPicker`)
  return context
}

/** Owns the committed icon and the open state for `IconPickerTrigger`, `IconPickerIcon` and `IconPickerContent`. */
export function IconPicker({ value, onValueChange, children }: IconPickerProps) {
  const [open, setOpen] = useState(false)
  const actionsRef = useRef<DialogActions>(null)
  const close = useCallback(() => {
    actionsRef.current?.close()
  }, [])
  const contextValue = useMemo(
    () => ({ value, onValueChange, open, close }),
    [value, onValueChange, open, close],
  )
  return (
    <IconPickerContext value={contextValue}>
      <Dialog open={open} onOpenChange={setOpen} actionsRef={actionsRef}>
        {children}
      </Dialog>
    </IconPickerContext>
  )
}

export type IconPickerTriggerSize = 'md' | 'lg' | 'xl' | '2xl' | '3xl'
export type IconPickerTriggerShape = 'square' | 'circle'

export type IconPickerTriggerProps = Omit<DialogTriggerProps, 'render'> & {
  /**
   * Size of the trigger, its default icon, and its corner edit badge.
   * Aligns with `@langgenius/dify-ui` T-shirt sizes (`md` 32px, `lg` 36px, `xl` 40px, `2xl` 56px, `3xl` 64px).
   * @default 'xl'
   */
  size?: IconPickerTriggerSize
  /**
   * Corner shape of the trigger and its default icon.
   * @default 'square'
   */
  shape?: IconPickerTriggerShape
}

const iconPickerTriggerVariants = cva(
  [
    'group/icon-picker-trigger relative inline-flex shrink-0 cursor-pointer items-center justify-center border-0 bg-transparent p-0 align-middle select-none',
    'disabled:cursor-not-allowed disabled:opacity-60 data-disabled:cursor-not-allowed data-disabled:opacity-60',
  ],
  {
    variants: {
      size: {
        md: 'size-8 rounded-lg',
        lg: 'size-9 rounded-[10px]',
        xl: 'size-10 rounded-[10px]',
        '2xl': 'size-14 rounded-2xl',
        '3xl': 'size-16 rounded-2xl',
      },
      shape: {
        square: '',
        circle: 'rounded-full',
      },
    },
    defaultVariants: {
      size: 'xl',
      shape: 'square',
    },
  },
)

const iconPickerTriggerBadgeVariants = cva(
  [
    'pointer-events-none absolute inline-flex items-center justify-center rounded-full border-[0.5px] border-components-button-secondary-border bg-components-panel-on-panel-item-bg text-text-tertiary shadow-xs',
    'transition-colors duration-150',
    'group-hover/icon-picker-trigger:border-components-button-secondary-border-hover group-hover/icon-picker-trigger:bg-components-panel-on-panel-item-bg-hover group-hover/icon-picker-trigger:text-text-primary',
    'group-data-popup-open/icon-picker-trigger:border-components-button-secondary-border-hover group-data-popup-open/icon-picker-trigger:bg-components-panel-on-panel-item-bg-hover group-data-popup-open/icon-picker-trigger:text-text-primary',
    'group-focus-visible/icon-picker-trigger:border-state-accent-solid group-focus-visible/icon-picker-trigger:text-text-accent',
    'group-disabled/icon-picker-trigger:hidden group-data-disabled/icon-picker-trigger:hidden',
  ],
  {
    variants: {
      size: {
        md: '-inset-e-1 -bottom-1 size-4',
        lg: '-inset-e-1 -bottom-1 size-4',
        xl: '-inset-e-1 -bottom-1 size-4.5',
        '2xl': '-inset-e-0.5 -bottom-0.5 size-5.5',
        '3xl': '-inset-e-0.5 -bottom-0.5 size-5.5',
      },
    },
    defaultVariants: {
      size: 'xl',
    },
  },
)

const iconPickerTriggerBadgeIconSize: Record<IconPickerTriggerSize, string> = {
  md: 'size-2.5',
  lg: 'size-2.5',
  xl: 'size-2.5',
  '2xl': 'size-3',
  '3xl': 'size-3',
}

type IconPickerIconProps = Pick<ComponentProps<typeof AppIcon>, 'size' | 'shape' | 'className'>

const iconPickerIconByTriggerSize: Record<
  IconPickerTriggerSize,
  { size: NonNullable<IconPickerIconProps['size']>; className?: string }
> = {
  md: { size: 'small' },
  lg: { size: 'medium' },
  xl: { size: 'large' },
  '2xl': { size: 'xxl' },
  '3xl': { size: 'xxl', className: 'size-16' },
}

/** Opens the picker with unified trigger semantics, sizing, focus indicator, and corner edit affordance. */
export function IconPickerTrigger({
  size = 'xl',
  shape = 'square',
  className,
  children,
  ...props
}: IconPickerTriggerProps) {
  const prefetchHandlers = usePrefetchOnIntent({
    enabled: !props.disabled,
    getQueries: () => [emojiCatalogOptions],
  })
  const defaultIcon = iconPickerIconByTriggerSize[size]
  return (
    <DialogTrigger
      {...mergeProps<typeof DialogTrigger>(prefetchHandlers, props)}
      className={(state) =>
        cn(
          iconPickerTriggerVariants({ size, shape }),
          typeof className === 'function' ? className(state) : className,
        )
      }
    >
      {children ?? (
        <IconPickerIcon size={defaultIcon.size} shape={shape} className={defaultIcon.className} />
      )}
      {!props.disabled && (
        <span aria-hidden="true" className={iconPickerTriggerBadgeVariants({ size })}>
          <span className={cn('i-ri-pencil-line', iconPickerTriggerBadgeIconSize[size])} />
        </span>
      )}
    </DialogTrigger>
  )
}

/** Shows the committed icon, usually inside `IconPickerTrigger`. */
export function IconPickerIcon(props: IconPickerIconProps) {
  const { value } = useIconPicker('IconPickerIcon')
  return (
    <AppIcon
      {...props}
      icon={
        value?.type === 'emoji'
          ? { icon_type: 'emoji', icon: value.icon, icon_background: value.background }
          : { icon_type: 'image', icon_url: value?.url }
      }
    />
  )
}

type IconPickerContentProps = {
  enableImageUpload?: boolean
  /** Offers the Agent Faces tab, for icons that belong to a native Agent. */
  enableAgentFaces?: boolean
  /** Faces to avoid when shuffling. Only applies with `enableAgentFaces`. */
  usedFaceIds?: readonly AgentFaceId[]
}

export function IconPickerContent({
  enableImageUpload,
  enableAgentFaces,
  usedFaceIds,
}: IconPickerContentProps) {
  const { t } = useTranslation(['app'])
  const { value, onValueChange, open, close } = useIconPicker('IconPickerContent')
  const popupRef = useRef<HTMLDivElement>(null)
  const focusTargetRef = useRef<HTMLElement | null>(null)
  const setFocusTarget = (element: HTMLElement | null) => {
    focusTargetRef.current = element
  }
  return (
    <DialogContent
      ref={popupRef}
      initialFocus={(interaction) =>
        interaction === 'touch' ? popupRef.current : (focusTargetRef.current ?? true)
      }
      className="w-80.5 overflow-hidden"
    >
      <DialogTitle className="sr-only">
        {t(($) => $['iconPicker.title'], { ns: 'app' })}
      </DialogTitle>
      <IconPickerSession
        defaultValue={value?.type === 'link' ? undefined : value}
        onConfirm={onValueChange}
        enableImageUpload={enableImageUpload}
        enableAgentFaces={enableAgentFaces}
        usedFaceIds={usedFaceIds}
        open={open}
        onClose={close}
        initialFocusRef={setFocusTarget}
      />
    </DialogContent>
  )
}

type IconPickerTab = IconPickerValue['type'] | 'face'
type FaceSession = {
  id: AgentFaceId
  /** The face the session opened with or last shuffled to. It keeps its gallery slot. */
  pinnedId: AgentFaceId
  /** Accent and gray surface overrides chosen in this session; other faces use their defaults. */
  styles: FaceStyles
}

function IconPickerSession({
  open,
  defaultValue,
  onConfirm,
  onClose,
  enableImageUpload = true,
  enableAgentFaces = false,
  usedFaceIds,
  initialFocusRef,
}: IconPickerContentProps & {
  /** Initial draft for each mounted dialog session; changes while open do not replace edits. */
  defaultValue?: Exclude<IconPickerInputValue, { type: 'link' }>
  onConfirm: (value: IconPickerValue) => void
  open: boolean
  onClose: () => void
  initialFocusRef: RefCallback<HTMLElement>
}) {
  const { t } = useTranslation(['app', 'common'])
  const describeRequestError = useRequestErrorDescriber()
  const imageEnabled = enableImageUpload && !DISABLE_UPLOAD_IMAGE_AS_ICON
  const initialFace =
    enableAgentFaces && defaultValue?.type === 'emoji'
      ? getAgentFaceByIcon(defaultValue.icon)
      : undefined
  const [activeTab, setActiveTab] = useState<IconPickerTab>(
    initialFace ? 'face' : defaultValue?.type === 'image' && imageEnabled ? 'image' : 'emoji',
  )
  const [faceSession, setFaceSession] = useState<FaceSession | undefined>(() => {
    if (!enableAgentFaces) return undefined
    if (initialFace) {
      const stored = parseFaceBackground(
        defaultValue?.type === 'emoji' ? defaultValue.background : undefined,
      )
      return {
        id: initialFace.id,
        pinnedId: initialFace.id,
        styles: {
          [initialFace.id]: {
            accent: stored.palette?.accent,
            surface: stored.surface?.id,
          },
        },
      }
    }
    const picked = pickAntiCollisionAgentFace({ usedFaceIds })
    return {
      id: picked.face.id,
      pinnedId: picked.face.id,
      styles: {
        [picked.face.id]: {
          accent: picked.accent,
          surface: picked.surfaceId,
        },
      },
    }
  })
  const face = faceSession && getAgentFaceById(faceSession.id)
  const faceStyle = face && {
    accent: faceSession.styles[face.id]?.accent ?? face.defaultPalette.accent,
    surface: faceSession.styles[face.id]?.surface ?? DEFAULT_FACE_SURFACE.id,
  }
  const faceDraft = face &&
    faceStyle && {
      type: 'emoji' as const,
      icon: formatAgentFaceIcon(face.id),
      background: formatFaceBackground(faceStyle.accent, faceStyle.surface),
    }
  const [emoji, setEmoji] = useState<EmojiIcon | undefined>(() =>
    defaultValue?.type === 'emoji' && !isAgentFaceIcon(defaultValue.icon)
      ? {
          ...defaultValue,
          icon: resolveEmoji(defaultValue.icon),
          background: defaultValue.background || defaultEmojiBackground,
        }
      : undefined,
  )
  const handleEmojiChange = useCallback((icon: string) => {
    setEmoji((current) =>
      current?.icon === icon
        ? current
        : {
            type: 'emoji',
            icon,
            background: current?.background ?? defaultEmojiBackground,
          },
    )
  }, [])
  const handleBackgroundChange = useCallback((background: string) => {
    setEmoji((current) =>
      !current || current.background === background ? current : { ...current, background },
    )
  }, [])
  const [imageDraft, setImageDraft] = useState<ImageIcon | ImageIconInputValue | null>(() =>
    defaultValue?.type === 'image' ? defaultValue : null,
  )
  const [preparing, setPreparing] = useState(false)
  const [, setRecentEmojis] = useRecentEmojis()
  const [preparationError, setPreparationError] = useState('')
  const isOpenRef = useRef(open)
  useLayoutEffect(() => {
    isOpenRef.current = open
    return () => {
      isOpenRef.current = false
    }
  }, [open])

  const upload = useMutation(
    consoleQuery.files.upload.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const uploading = preparing || upload.isPending
  const uploadError =
    preparationError ||
    (upload.isError
      ? describeRequestError(
          upload.error,
          t(($) => $['imageUploader.uploadFromComputerUploadError'], { ns: 'common' }),
        )
      : '')
  const handleImageChange = (value: ImageIconInputValue | null) => {
    if (!uploading) setImageDraft(value)
  }
  const clearImageError = () => {
    if (uploading) return
    setPreparationError('')
    upload.reset()
  }
  const confirm = async () => {
    if (activeTab === 'face') {
      if (!faceDraft) return
      onConfirm(faceDraft)
      onClose()
    } else if (activeTab === 'emoji') {
      if (!emoji) return
      setRecentEmojis((recent) => addRecentEmoji(recent, emoji.icon))
      onConfirm(emoji)
      onClose()
    } else if (imageDraft) {
      if (!imageEnabled || uploading) return
      if (imageDraft.type === 'image') {
        onConfirm(imageDraft)
        onClose()
        return
      }
      setPreparationError('')
      upload.reset()
      setPreparing(true)
      try {
        let file: File
        if (imageDraft.type === 'file') file = imageDraft.file
        else {
          const blob = await getCroppedImg(imageDraft.url, imageDraft.area, imageDraft.fileName)
          file = new File([blob], imageDraft.fileName, { type: blob.type })
        }
        if (!isOpenRef.current) return
        if (file.size > 3 * 1024 * 1024) {
          setPreparationError(
            t(($) => $['imageUploader.uploadFromComputerLimit'], { ns: 'common', size: 3 }),
          )
          return
        }
        const url = await readImageDataURL(file)
        if (!isOpenRef.current) return
        upload.mutate(
          { body: { file } },
          {
            onSuccess: (uploaded) => {
              if (!isOpenRef.current) return
              onConfirm({ type: 'image', fileId: uploaded.id, url })
              onClose()
            },
          },
        )
      } catch {
        if (isOpenRef.current)
          setPreparationError(
            t(($) => $['imageUploader.uploadFromComputerReadError'], { ns: 'common' }),
          )
      } finally {
        if (isOpenRef.current) setPreparing(false)
      }
    }
  }

  const availableTabs: IconPickerTab[] = [
    ...(enableAgentFaces ? (['face'] as const) : []),
    'emoji',
    ...(imageEnabled ? (['image'] as const) : []),
  ]
  const showTabs = availableTabs.length > 1

  return (
    <Tabs
      value={activeTab}
      onValueChange={(value) => {
        if (value === 'face' || value === 'emoji' || value === 'image') setActiveTab(value)
      }}
      className="flex h-[min(479px,calc(100dvh-2rem-1px))] min-h-0 flex-col"
    >
      {showTabs && (
        <div
          className={cn(
            'shrink-0 px-3 pt-3 pb-2',
            activeTab === 'image' && 'border-b border-divider-subtle',
          )}
        >
          <TabsList
            aria-label={t(($) => $['iconPicker.title'], { ns: 'app' })}
            className="gap-px rounded-[10px] bg-components-segmented-control-bg-normal p-0.5"
          >
            {availableTabs.map((kind) => (
              <TabsTab
                key={kind}
                value={kind}
                disabled={uploading}
                className="flex h-7 flex-1 items-center justify-center gap-1 rounded-lg border-0 px-1.5 py-1 system-sm-medium whitespace-nowrap data-active:bg-components-segmented-control-item-active-bg data-active:text-text-accent-light-mode-only data-active:shadow-xs"
              >
                {kind === 'face' ? (
                  <span aria-hidden="true" className="i-ri-user-smile-line size-4 shrink-0" />
                ) : (
                  <span
                    aria-hidden="true"
                    className={
                      kind === 'image' ? 'i-ri-image-circle-ai-line size-4 shrink-0' : 'text-base'
                    }
                  >
                    {kind === 'emoji' ? '🤖' : null}
                  </span>
                )}
                {t(
                  ($) =>
                    $[
                      kind === 'face'
                        ? 'iconPicker.faces'
                        : kind === 'emoji'
                          ? 'iconPicker.emoji'
                          : 'iconPicker.image'
                    ],
                  { ns: 'app' },
                )}
              </TabsTab>
            ))}
          </TabsList>
        </div>
      )}
      {/* Every panel keeps its layout, so scroll and crop positions survive a visit to another tab. */}
      <div className="grid min-h-0 flex-1 grid-cols-1 grid-rows-1">
        {faceSession && faceDraft && (
          <TabsPanel
            keepMounted
            value="face"
            tabIndex={-1}
            className="col-start-1 row-start-1 flex min-h-0 flex-col data-hidden:invisible"
          >
            <FaceIconEditor
              firstItemRef={activeTab === 'face' ? initialFocusRef : undefined}
              value={faceDraft}
              pinnedFaceId={faceSession.pinnedId}
              styleByFaceId={faceSession.styles}
              onFaceChange={(id) => setFaceSession({ ...faceSession, id })}
              onAccentChange={(accent) =>
                setFaceSession({
                  ...faceSession,
                  styles: {
                    ...faceSession.styles,
                    [faceSession.id]: { ...faceSession.styles[faceSession.id], accent },
                  },
                })
              }
              onSurfaceChange={(surface) =>
                setFaceSession({
                  ...faceSession,
                  styles: {
                    ...faceSession.styles,
                    [faceSession.id]: { ...faceSession.styles[faceSession.id], surface },
                  },
                })
              }
            />
          </TabsPanel>
        )}
        {showTabs ? (
          <TabsPanel
            keepMounted
            value="emoji"
            tabIndex={-1}
            className="col-start-1 row-start-1 flex min-h-0 flex-col data-hidden:invisible"
          >
            <EmojiIconEditor
              inputRef={activeTab === 'emoji' ? initialFocusRef : undefined}
              value={emoji}
              onEmojiChange={handleEmojiChange}
              onBackgroundChange={handleBackgroundChange}
            />
          </TabsPanel>
        ) : (
          <div className="flex min-h-0 flex-col pt-3">
            <EmojiIconEditor
              inputRef={activeTab === 'emoji' ? initialFocusRef : undefined}
              value={emoji}
              onEmojiChange={handleEmojiChange}
              onBackgroundChange={handleBackgroundChange}
            />
          </div>
        )}
        {imageEnabled && (
          <TabsPanel
            keepMounted
            value="image"
            tabIndex={-1}
            className="col-start-1 row-start-1 flex min-h-0 flex-col overflow-y-auto data-hidden:invisible"
          >
            <ImageIconInput
              className="flex-1"
              previewUrl={imageDraft?.type === 'image' ? imageDraft.url : undefined}
              initialFocusRef={activeTab === 'image' ? initialFocusRef : undefined}
              disabled={uploading}
              onChange={handleImageChange}
              onEdit={clearImageError}
            />
          </TabsPanel>
        )}
      </div>
      {activeTab === 'image' && uploadError && (
        <p role="alert" className="px-3 text-text-destructive">
          {uploadError}
        </p>
      )}
      <div className="flex shrink-0 gap-2 border-t border-divider-subtle bg-components-panel-bg-blur p-3 backdrop-blur-sm">
        {activeTab !== 'image' ? (
          <Button
            className="min-w-0 flex-1"
            onClick={() => {
              if (activeTab === 'face') {
                if (!faceSession || !face || !faceStyle) return
                const next = pickAntiCollisionAgentFace({
                  usedFaceIds,
                  avoidAccents: [faceStyle.accent],
                  avoidSurfaceIds: [faceStyle.surface],
                  current: face,
                })
                setFaceSession({
                  id: next.face.id,
                  pinnedId: next.face.id,
                  styles: {
                    ...faceSession.styles,
                    [next.face.id]: { accent: next.accent, surface: next.surfaceId },
                  },
                })
                return
              }
              setEmoji({
                type: 'emoji',
                icon: getRandomEmoji(emoji?.icon),
                background: getRandomEmojiBackground(emoji?.background),
              })
            }}
          >
            <span className="i-ri-dice-line size-4" aria-hidden="true" />
            {t(($) => $['iconPicker.tryYourLuck'], { ns: 'app' })}
          </Button>
        ) : (
          <DialogClose render={<Button className="min-w-0 flex-1" />}>
            {t(($) => $['iconPicker.cancel'], { ns: 'app' })}
          </DialogClose>
        )}
        <Button
          variant="primary"
          className="min-w-0 flex-1"
          disabled={
            activeTab === 'face' ? !faceDraft : activeTab === 'emoji' ? !emoji : !imageDraft
          }
          loading={uploading}
          onClick={() => void confirm()}
        >
          {t(($) => $['iconPicker.ok'], { ns: 'app' })}
        </Button>
      </div>
    </Tabs>
  )
}

function readImageDataURL(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string') resolve(reader.result)
      else reject(new Error('Invalid image preview'))
    }
    reader.onerror = () => reject(reader.error ?? new Error('Failed to read image'))
    reader.onabort = () => reject(new DOMException('Image read aborted', 'AbortError'))
    reader.readAsDataURL(file)
  })
}
