import type { Ref } from 'react'
import type { AgentFaceEntry, AgentFaceIcon, AgentFaceId, FaceEyes, FaceTop } from './faces'
import type { FacePaletteAccent } from './palette'
import { cn } from '@langgenius/dify-ui/cn'
import { RadioGroup, RadioItem } from '@langgenius/dify-ui/radio-group'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { AgentFaceArt } from './art'
import { formatAgentFaceIcon, getAgentFaceByIcon, getAgentFaceById } from './faces'
import { FACE_PALETTES, resolveFacePalette } from './palette'
import { getCuratedAgentFaces } from './selection'

export type FaceIconDraft = {
  readonly icon: AgentFaceIcon
  readonly background: FacePaletteAccent
}

export type FaceAccents = Readonly<Partial<Record<AgentFaceId, FacePaletteAccent>>>

export type FaceIconEditorProps = {
  value: FaceIconDraft
  /**
   * Session-stable face ID anchored on dialog open or "Try your luck".
   * Keeping slot pinning owned by the session (not derived from `value`) prevents the
   * 4×5 gallery from shifting when the user clicks between grid tiles.
   */
  pinnedFaceId?: AgentFaceId
  /** Accents set in this session. Other faces show, and select with, their default accent. */
  accentByFaceId: FaceAccents
  onFaceChange: (icon: AgentFaceIcon, accent: FacePaletteAccent) => void
  onBackgroundChange: (accent: FacePaletteAccent) => void
  firstItemRef?: Ref<HTMLElement>
}

const EYES_I18N_KEY = {
  cyclops: 'iconPicker.agentFace.eyes.cyclops',
  bar: 'iconPicker.agentFace.eyes.bar',
  tall: 'iconPicker.agentFace.eyes.tall',
  big: 'iconPicker.agentFace.eyes.big',
  dots: 'iconPicker.agentFace.eyes.dots',
} as const satisfies Record<FaceEyes, `iconPicker.agentFace.eyes.${FaceEyes}`>

const TOP_I18N_KEY = {
  i: 'iconPicker.agentFace.top.i',
  twin: 'iconPicker.agentFace.top.twin',
  dot: 'iconPicker.agentFace.top.dot',
  hook: 'iconPicker.agentFace.top.hook',
  none: 'iconPicker.agentFace.top.none',
} as const satisfies Record<FaceTop, `iconPicker.agentFace.top.${FaceTop}`>

export function FaceIconEditor({
  value,
  pinnedFaceId,
  accentByFaceId,
  onFaceChange,
  onBackgroundChange,
  firstItemRef,
}: FaceIconEditorProps) {
  const { t } = useTranslation(['app'])
  const styleLabelId = useId()
  const curatedFaces = getCuratedAgentFaces()
  const selectedFace = getAgentFaceByIcon(value.icon) ?? curatedFaces[0]!
  const activePalette = resolveFacePalette(selectedFace.defaultPaletteIndex, value.background)

  // A pinned face outside the curated set takes the first slot, so the other tiles never move.
  const pinnedFace = pinnedFaceId ? getAgentFaceById(pinnedFaceId) : undefined
  const orderedFaces =
    pinnedFace && !curatedFaces.includes(pinnedFace)
      ? [pinnedFace, ...curatedFaces.slice(1)]
      : curatedFaces

  const selectedSlotIndex = orderedFaces.findIndex(
    (face) => formatAgentFaceIcon(face.id) === value.icon,
  )
  const focusSlotIndex = selectedSlotIndex >= 0 ? selectedSlotIndex : 0

  const formatAccessibleName = (face: AgentFaceEntry, accentOverride?: FacePaletteAccent) => {
    const palette = resolveFacePalette(face.defaultPaletteIndex, accentOverride)
    return [
      t(($) => $[EYES_I18N_KEY[face.attrs.eyes]], { ns: 'app' }),
      t(($) => $[TOP_I18N_KEY[face.attrs.top]], { ns: 'app' }),
      t(($) => $[palette.colorKey], { ns: 'app' }),
    ].join(', ')
  }

  const selectedAccessibleName = formatAccessibleName(selectedFace, activePalette.accent)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <output className="sr-only" aria-live="polite" aria-atomic="true">
        {t(($) => $['iconPicker.agentFace.currentFace'], {
          ns: 'app',
          face: selectedAccessibleName,
        })}
      </output>

      <div className="min-h-0 flex-1 scroll-py-1.5 overflow-y-auto px-3 py-1.5">
        <RadioGroup<AgentFaceIcon>
          aria-label={t(($) => $['iconPicker.agentFace.chooseFace'], { ns: 'app' })}
          value={value.icon}
          onValueChange={(nextIcon) => {
            const nextFace = getAgentFaceByIcon(nextIcon)
            if (!nextFace) return
            onFaceChange(
              formatAgentFaceIcon(nextFace.id),
              resolveFacePalette(nextFace.defaultPaletteIndex, accentByFaceId[nextFace.id]).accent,
            )
          }}
          className="grid grid-cols-4 content-start justify-items-center gap-1"
        >
          {orderedFaces.map((face, index) => {
            const faceIcon = formatAgentFaceIcon(face.id)
            const isSelected = value.icon === faceIcon
            const faceAccent = isSelected ? activePalette.accent : accentByFaceId[face.id]
            return (
              <RadioItem<AgentFaceIcon>
                key={face.id}
                ref={index === focusSlotIndex ? firstItemRef : undefined}
                value={faceIcon}
                aria-label={formatAccessibleName(face, faceAccent)}
                className={cn(
                  'flex size-13 items-center justify-center rounded-full outline-offset-1 outline-state-accent-solid transition-colors duration-150',
                  'focus-visible:outline-2 focus-visible:outline-solid',
                  '[@media(hover:hover)_and_(pointer:fine)]:hover:bg-state-base-hover',
                  'data-checked:ring-[1.5px] data-checked:ring-components-option-card-option-selected-border data-checked:ring-inset',
                )}
              >
                <span className="relative block size-11 overflow-hidden rounded-full border-[0.5px] border-divider-regular">
                  <AgentFaceArt face={face} accent={faceAccent} detail="full" shape="circle" />
                </span>
              </RadioItem>
            )
          })}
        </RadioGroup>
      </div>

      <section className="shrink-0 border-t border-divider-subtle bg-components-panel-bg-blur px-3 pt-2 pb-2.5 backdrop-blur-sm">
        <h3
          id={styleLabelId}
          className="px-0.5 py-1 system-xs-semibold-uppercase text-text-primary"
        >
          {t(($) => $['iconPicker.chooseStyle'], { ns: 'app' })}
        </h3>
        <RadioGroup<FacePaletteAccent>
          aria-labelledby={styleLabelId}
          value={activePalette.accent}
          onValueChange={onBackgroundChange}
          className="grid grid-cols-8 justify-items-center gap-1 pt-0.5"
        >
          {FACE_PALETTES.map((pair) => {
            const isSelected = activePalette.accent === pair.accent
            return (
              <RadioItem<FacePaletteAccent>
                key={pair.id}
                value={pair.accent}
                aria-label={t(($) => $[pair.colorKey], { ns: 'app' })}
                className={cn(
                  'flex size-8 items-center justify-center rounded-full outline-offset-1 outline-state-accent-solid transition-colors duration-150',
                  'focus-visible:outline-2 focus-visible:outline-solid',
                  '[@media(hover:hover)_and_(pointer:fine)]:hover:bg-state-base-hover',
                  'data-checked:ring-[1.5px] data-checked:ring-components-option-card-option-selected-border data-checked:ring-inset',
                )}
              >
                <span
                  aria-hidden="true"
                  className="relative flex size-6 items-center justify-center rounded-full ring-1 ring-black/10 ring-inset dark:ring-white/15"
                  style={{ backgroundColor: pair.layer }}
                >
                  {isSelected ? (
                    <span className="i-ri-check-line size-3.5 text-[#0033FF]" />
                  ) : (
                    <span
                      className="size-2.5 rounded-full"
                      style={{ backgroundColor: pair.accent }}
                    />
                  )}
                </span>
              </RadioItem>
            )
          })}
        </RadioGroup>
      </section>
    </div>
  )
}
