import { Infotip, InfotipContent, InfotipTitle, InfotipTrigger } from '@langgenius/dify-ui/infotip'

export function InfotipTitleDemo() {
  return (
    <div className="flex items-center gap-1.5 system-sm-medium text-text-secondary">
      <span>High priority</span>
      <Infotip>
        <InfotipTrigger
          aria-label="Processing priority"
          iconVariant="information"
          className="data-popup-open:text-text-secondary"
        />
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
  )
}
