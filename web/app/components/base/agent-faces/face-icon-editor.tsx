import type { Ref } from 'react'
import type { AgentFaceEntry, FaceEyes, FaceTop } from './faces'
import type { AgentFaceSeedText } from './semantic-match'
import { cn } from '@langgenius/dify-ui/cn'
import { RadioGroup, RadioItem } from '@langgenius/dify-ui/radio-group'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { AgentFaceArt } from './art'
import { formatAgentFaceIcon, getAgentFaceByIcon } from './faces'
import { FACE_PALETTES, resolveFacePalette } from './palette'
import { CURATED_AGENT_FACES } from './selection'
import { matchAgentFaceCandidates } from './semantic-match'

export type FaceIconDraft = {
  icon: string
  background: string
}

export type FaceIconEditorProps = {
  value: FaceIconDraft
  seedText?: AgentFaceSeedText
  usedFaceIds?: readonly string[]
  onFaceChange: (icon: string, accent: string) => void
  onBackgroundChange: (accent: string) => void
  firstItemRef?: Ref<HTMLElement>
}

const EYES_I18N_KEY: Record<FaceEyes, `iconPicker.agentFace.eyes.${FaceEyes}`> = {
  cyclops: 'iconPicker.agentFace.eyes.cyclops',
  bar: 'iconPicker.agentFace.eyes.bar',
  tall: 'iconPicker.agentFace.eyes.tall',
  big: 'iconPicker.agentFace.eyes.big',
  dots: 'iconPicker.agentFace.eyes.dots',
}

const TOP_I18N_KEY: Record<FaceTop, `iconPicker.agentFace.top.${FaceTop}`> = {
  i: 'iconPicker.agentFace.top.i',
  twin: 'iconPicker.agentFace.top.twin',
  dot: 'iconPicker.agentFace.top.dot',
  hook: 'iconPicker.agentFace.top.hook',
  none: 'iconPicker.agentFace.top.none',
}

const GALLERY_SLOT_COUNT = 20

export default function FaceIconEditor({
  value,
  seedText,
  usedFaceIds,
  onFaceChange,
  onBackgroundChange,
  firstItemRef,
}: FaceIconEditorProps) {
  const { t } = useTranslation(['app'])
  const styleLabelId = useId()

  const trimmedName = seedText?.name?.trim() ?? ''
  const trimmedRole = seedText?.role?.trim() ?? ''
  const trimmedDescription = seedText?.description?.trim() ?? ''
  const hasSeedText = Boolean(trimmedName || trimmedRole || trimmedDescription)

  const selectedFace = getAgentFaceByIcon(value.icon) ?? CURATED_AGENT_FACES[0]!
  const activePalette = resolveFacePalette(selectedFace.defaultPaletteIndex, value.background)

  // Silently surface up to 4 semantically matched variants for the agent's text in Row 1,
  // and keep the current selection visible within the single-screen 4×5 gallery (no text banner).
  const matchedEntries = hasSeedText
    ? matchAgentFaceCandidates(
        { name: trimmedName, role: trimmedRole, description: trimmedDescription, usedFaceIds },
        4,
      )
    : []

  const matchedAccentById = new Map(
    matchedEntries.map((entry) => [entry.face.id, entry.palette.accent] as const),
  )

  const orderedFaces: AgentFaceEntry[] = []
  const seenIds = new Set<string>()
  const pushUnique = (face: AgentFaceEntry) => {
    if (seenIds.has(face.id) || orderedFaces.length >= GALLERY_SLOT_COUNT) return
    seenIds.add(face.id)
    orderedFaces.push(face)
  }

  for (const entry of matchedEntries) pushUnique(entry.face)
  const needsSelectedPin =
    !seenIds.has(selectedFace.id) &&
    !CURATED_AGENT_FACES.slice(0, GALLERY_SLOT_COUNT - orderedFaces.length).some(
      (face) => face.id === selectedFace.id,
    )
  if (needsSelectedPin) pushUnique(selectedFace)
  for (const face of CURATED_AGENT_FACES) pushUnique(face)

  const formatAccessibleName = (face: AgentFaceEntry, accentOverride?: string | null) => {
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
        <RadioGroup
          aria-label={t(($) => $['iconPicker.agentFace.chooseFace'], { ns: 'app' })}
          value={value.icon}
          onValueChange={(next) => {
            const nextIcon = String(next)
            const nextFace = getAgentFaceByIcon(nextIcon)
            if (nextFace) {
              const preferredAccent =
                matchedAccentById.get(nextFace.id) ??
                resolveFacePalette(nextFace.defaultPaletteIndex).accent
              onFaceChange(nextIcon, preferredAccent)
            }
          }}
          className="grid grid-cols-4 content-start justify-items-center gap-1"
        >
          {orderedFaces.map((face, index) => {
            const faceIcon = formatAgentFaceIcon(face.id)
            const isSelected = value.icon === faceIcon
            const faceAccent = isSelected ? activePalette.accent : matchedAccentById.get(face.id)
            return (
              <RadioItem
                key={face.id}
                ref={index === 0 ? (firstItemRef as Ref<HTMLButtonElement>) : undefined}
                value={faceIcon}
                aria-label={formatAccessibleName(face, faceAccent)}
                className={cn(
                  'flex size-13 items-center justify-center rounded-full outline-offset-1 outline-state-accent-solid transition-colors',
                  'focus-visible:outline-2 focus-visible:outline-solid',
                  'motion-safe:transition-[transform,background-color] motion-safe:duration-150 motion-safe:ease-[cubic-bezier(0.23,1,0.32,1)] motion-safe:active:scale-[0.96]',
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
        <RadioGroup
          aria-labelledby={styleLabelId}
          value={activePalette.accent.toUpperCase()}
          onValueChange={(next) => onBackgroundChange(String(next))}
          className="grid grid-cols-8 justify-items-center gap-1 pt-0.5"
        >
          {FACE_PALETTES.map((pair) => {
            const isSelected = activePalette.accent.toUpperCase() === pair.accent.toUpperCase()
            return (
              <RadioItem
                key={pair.id}
                value={pair.accent.toUpperCase()}
                aria-label={t(($) => $[pair.colorKey], { ns: 'app' })}
                className={cn(
                  'flex size-8 items-center justify-center rounded-full outline-offset-1 outline-state-accent-solid transition-colors',
                  'focus-visible:outline-2 focus-visible:outline-solid',
                  'motion-safe:transition-[transform,background-color] motion-safe:duration-150 motion-safe:ease-[cubic-bezier(0.23,1,0.32,1)] motion-safe:active:scale-[0.94]',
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
