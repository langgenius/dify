/** `<meta>` in the built document that names the build, whichever file a change ended up in. */
export const BUILD_ID_META_NAME = 'dify-build'

/** Type of the inert `<script>` that tells the web server which files each route needs. */
export const ROUTE_PRELOADS_TYPE = 'dify/route-preloads'

export type RoutePreloads = {
  files: string[]
  /** Route path and the indexes of the files its first render needs. */
  routes: [path: string, files: number[]][]
  /** Routes whose first render needs translations, and the index of the file to load, by locale. */
  translations: { routes: string[]; files: Record<string, number> }[]
}
