import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'

/** Whether the window is too narrow to show a list beside the sheet of its items. */
export const useViewerCoversList = () => useMediaQuery('(width < 80rem)', {})
