import { Infotip, InfotipContent, InfotipTitle, InfotipTrigger } from '@langgenius/dify-ui/infotip'

export function InfotipTitleDemo() {
  return (
    <Infotip>
      <InfotipTrigger aria-label="Processing priority" iconVariant="information" />
      <InfotipContent className="w-60">
        <InfotipTitle className="system-xs-semibold text-text-primary">
          Processing priority
        </InfotipTitle>
        <p>Documents with a higher priority are indexed first when several are waiting.</p>
      </InfotipContent>
    </Infotip>
  )
}
