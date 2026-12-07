import { memo } from 'react'
import AudioPlayer from './AudioPlayer'

type Props = {
  srcs: string[]
}

const AudioGallery = ({ srcs }: Props) => {
  const validSrcs = srcs.filter((src) => src)
  if (validSrcs.length === 0) return null

  return (
    <div className="my-3">
      <AudioPlayer srcs={validSrcs} />
    </div>
  )
}

export default memo(AudioGallery)
