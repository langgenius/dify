import { Infotip, InfotipContent, InfotipTitle, InfotipTrigger } from '@langgenius/dify-ui/infotip'

export function InfotipTitleDemo() {
  return (
    <div className="flex w-full max-w-80 items-center justify-between gap-3 rounded-xl border border-divider-subtle bg-components-panel-bg px-4 py-3">
      <div className="min-w-0">
        <p className="system-sm-semibold text-text-primary">Indexing queue</p>
        <p className="system-xs-regular text-text-tertiary tabular-nums">3 documents waiting</p>
      </div>
      <div className="flex shrink-0 items-center gap-1.5 system-xs-medium text-text-secondary">
        <span>High priority</span>
        <Infotip>
          <InfotipTrigger aria-label="Processing priority" iconVariant="information" />
          <InfotipContent className="w-60">
            <InfotipTitle className="system-xs-semibold text-text-primary">
              Processing priority
            </InfotipTitle>
            <p className="mt-1">
              Documents with a higher priority are indexed first when several are waiting.
            </p>
          </InfotipContent>
        </Infotip>
      </div>
    </div>
  )
}
