import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'

function DefaultFormats({
  label,
  hint,
  formats,
}: {
  label: string
  hint: string
  formats: string[]
}) {
  const labelId = useId()
  return (
    <div className="flex flex-wrap items-center gap-1 system-xs-regular text-text-tertiary">
      <span id={labelId}>{label}</span>
      <Infotip>
        <InfotipTrigger aria-labelledby={labelId} />
        <InfotipContent aria-labelledby={labelId}>{hint}</InfotipContent>
      </Infotip>
      <span className="px-0.5 system-xs-medium text-text-secondary">
        {formats.join(', ') || '—'}
      </span>
    </div>
  )
}

export function AgentAbout({
  description,
  inputFormats,
  outputFormats,
}: {
  description: string
  inputFormats: string[]
  outputFormats: string[]
}) {
  const { t } = useTranslation(['agentRoster'])
  return (
    <section>
      <h2 className="pb-2 body-lg-regular leading-6 font-medium text-text-secondary">
        {t(($) => $['external.overview.about'])}
      </h2>
      <p className="body-md-regular wrap-break-word text-text-secondary">{description}</p>
      <div className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
        <DefaultFormats
          label={t(($) => $['external.overview.defaultInputFormats'])}
          hint={t(($) => $['external.overview.defaultInputFormatsHint'])}
          formats={inputFormats}
        />
        <DefaultFormats
          label={t(($) => $['external.overview.defaultOutputFormats'])}
          hint={t(($) => $['external.overview.defaultOutputFormatsHint'])}
          formats={outputFormats}
        />
      </div>
    </section>
  )
}
