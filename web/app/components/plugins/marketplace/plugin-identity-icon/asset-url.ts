// The icon endpoint serves the primary asset. The manifest names any theme
// variant relative to the package's public _assets directory.
export function getDarkIconUrl(iconUrl: string, darkAsset?: string) {
  if (!darkAsset) return undefined
  if (/^(?:https?:\/\/|\/)/i.test(darkAsset)) return darkAsset

  const assetPath = darkAsset
    .replace(/^\.\//, '')
    .replace(/^(?:[^/]+\/packages\/[^/]+\/)?_assets\//, '')
  if (!assetPath || assetPath.split('/').some((part) => !part || part === '.' || part === '..'))
    return undefined
  return `${iconUrl.replace(/\/icon$/, '')}/_assets/${assetPath.split('/').map(encodeURIComponent).join('/')}`
}
