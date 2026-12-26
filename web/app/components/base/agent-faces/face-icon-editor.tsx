import type { Ref } from 'react'
import type { AgentFaceEntry, AgentFaceIcon, AgentFaceId, FaceEyes, FaceTop } from './faces'
import type { FacePaletteAccent } from './palette'
import type { AgentFaceSeedText } from './semantic-match'
import { cn } from '@langgenius/dify-ui/cn'
import { RadioGroup, RadioItem } from '@langgenius/dify-ui/radio-group'
import { useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AgentFaceArt } from './art'
import { agentFaceClassifierOptions } from './classifier'
import { formatAgentFaceIcon, getAgentFaceByIcon, getAgentFaceById } from './faces'
import { FACE_PALETTES, resolveFacePalette } from './palette'
import { getCuratedAgentFaces } from './selection'
import { matchAgentFaceCandidates } from './semantic-match'

export type FaceIconDraft = {
  readonly icon: AgentFaceIcon
  readonly background: FacePaletteAccent
}

export type FaceIconEditorProps = {
  value: FaceIconDraft
  /**
   * Session-stable face ID anchored on dialog open or "Try your luck".
   * Keeping slot pinning owned by the session (not derived from `value`) prevents the
   * 4×5 gallery from shifting when the user clicks between grid tiles.
   */
  pinnedFaceId?: AgentFaceId
  seedText?: AgentFaceSeedText
  usedFaceIds?: readonly AgentFaceId[]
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

const GALLERY_SLOT_COUNT = 20

export function FaceIconEditor({
  value,
  pinnedFaceId,
  seedText,
  usedFaceIds,
  onFaceChange,
  onBackgroundChange,
  firstItemRef,
}: FaceIconEditorProps) {
  const { t } = useTranslation(['app'])
  const styleLabelId = useId()
  // If the user already picks a tile before a cold classifier chunk arrives,
  // freeze the grid so late-arriving semantic matches never shift tiles under their cursor.
  const [allowLateMatch, setAllowLateMatch] = useState(true)

  const curatedFaces = getCuratedAgentFaces()
  const trimmedName = seedText?.name?.trim() ?? ''
  const trimmedRole = seedText?.role?.trim() ?? ''
  const trimmedDescription = seedText?.description?.trim() ?? ''
  const hasSeedText = Boolean(trimmedName || trimmedRole || trimmedDescription)

  const { data: classifierModel } = useQuery({
    ...agentFaceClassifierOptions,
    enabled: hasSeedText,
  })
  const activeClassifier = allowLateMatch ? classifierModel : undefined

  const selectedFace = getAgentFaceByIcon(value.icon) ?? curatedFaces[0]!
  const activePalette = resolveFacePalette(selectedFace.defaultPaletteIndex, value.background)

  // Silently surface up to 4 semantically matched variants for the agent's text in Row 1
  // inside the single-screen 4×5 gallery.
  const matchedEntries =
    hasSeedText && activeClassifier
      ? matchAgentFaceCandidates(
          activeClassifier,
          { name: trimmedName, role: trimmedRole, description: trimmedDescription, usedFaceIds },
          4,
        )
      : []

  const matchedAccentById = new Map<AgentFaceId, FacePaletteAccent>(
    matchedEntries.map((entry) => [entry.face.id, entry.palette.accent] as const),
  )

  const baseFaces: AgentFaceEntry[] = []
  const baseIds = new Set<AgentFaceId>()
  const pushBase = (face: AgentFaceEntry) => {
    if (baseIds.has(face.id) || baseFaces.length >= GALLERY_SLOT_COUNT) return
    baseIds.add(face.id)
    baseFaces.push(face)
  }

  for (const entry of matchedEntries) pushBase(entry.face)
  for (const face of curatedFaces) pushBase(face)

  // If the session-pinned face (initial avatar or "Try your luck" roll) is outside `baseFaces`,
  // swap it in-place at `pinIndex` rather than inserting and shifting the rest of the grid.
  const pinnedFace = pinnedFaceId ? getAgentFaceById(pinnedFaceId) : undefined
  const pinIndex = Math.min(matchedEntries.length, Math.max(baseFaces.length - 1, 0))
  const orderedFaces =
    pinnedFace && !baseIds.has(pinnedFace.id)
      ? baseFaces.map((face, index) => (index === pinIndex ? pinnedFace : face))
      : baseFaces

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
            if (!classifierModel) setAllowLateMatch(false)
            const nextFace = getAgentFaceByIcon(nextIcon)
            if (!nextFace) return
            const preferredAccent =
              matchedAccentById.get(nextFace.id) ??
              resolveFacePalette(nextFace.defaultPaletteIndex).accent
            onFaceChange(formatAgentFaceIcon(nextFace.id), preferredAccent)
          }}
          className="grid grid-cols-4 content-start justify-items-center gap-1"
        >
          {orderedFaces.map((face, index) => {
            const faceIcon = formatAgentFaceIcon(face.id)
            const isSelected = value.icon === faceIcon
            const faceAccent = isSelected ? activePalette.accent : matchedAccentById.get(face.id)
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
