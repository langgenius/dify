import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { findMissingKeys, getTranslationSourceKey } from '@dify/tooling/i18n-plurals'
import data from '../i18n/languages.ts'
import { findValueIssues, formatValueIssue } from './check-i18n-values.ts'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)
const repoRoot = path.resolve(__dirname, '../..')

const extensionCatalogPath = path.resolve(__dirname, '../extensions/catalog.ts')
const extensionLocalesDirs = fs.existsSync(extensionCatalogPath)
  ? Object.values(
      (await import(pathToFileURL(extensionCatalogPath).href)).discoverExtensionPackages(repoRoot),
    )
      .map((pkg) => pkg.localesDir)
      .filter(Boolean)
  : []

const allLocalesDirs = [path.resolve(__dirname, '../i18n/locales'), ...extensionLocalesDirs]

function resolveLocaleFilePath(language, fileName) {
  for (const dir of allLocalesDirs) {
    const candidate = path.join(dir, language, `${fileName}.json`)
    if (fs.existsSync(candidate)) return candidate
  }
  return path.join(allLocalesDirs[0], language, `${fileName}.json`)
}

const targetLanguage = 'en-US'

const languages = data.languages
  .filter((language) => language.supported)
  .map((language) => language.value)

function parseArgs(argv) {
  const args = {
    files: [],
    languages: [],
    autoRemove: false,
    help: false,
    errors: [],
  }

  const collectValues = (startIndex) => {
    const values = []
    let cursor = startIndex + 1
    while (cursor < argv.length && !argv[cursor].startsWith('--')) {
      const value = argv[cursor].trim()
      if (value) values.push(value)
      cursor++
    }
    return { values, nextIndex: cursor - 1 }
  }

  const validateList = (values, flag) => {
    if (!values.length) {
      args.errors.push(`${flag} requires at least one value. Example: ${flag} app billing`)
      return false
    }

    const invalid = values.find((value) => value.includes(','))
    if (invalid) {
      args.errors.push(`${flag} expects space-separated values. Example: ${flag} app billing`)
      return false
    }

    return true
  }

  for (let index = 2; index < argv.length; index++) {
    const arg = argv[index]

    if (arg === '--auto-remove') {
      args.autoRemove = true
      continue
    }

    if (arg === '--help' || arg === '-h') {
      args.help = true
      break
    }

    if (arg.startsWith('--file=')) {
      args.errors.push('--file expects space-separated values. Example: --file app billing')
      continue
    }

    if (arg === '--file') {
      const { values, nextIndex } = collectValues(index)
      if (validateList(values, '--file')) args.files.push(...values)
      index = nextIndex
      continue
    }

    if (arg.startsWith('--lang=')) {
      args.errors.push('--lang expects space-separated values. Example: --lang zh-Hans ja-JP')
      continue
    }

    if (arg === '--lang') {
      const { values, nextIndex } = collectValues(index)
      if (validateList(values, '--lang')) args.languages.push(...values)
      index = nextIndex
      continue
    }
  }

  return args
}

function printHelp() {
  console.log(`Usage: pnpm run i18n:check [options]

Options:
  --file <name...>  Check only specific files; provide space-separated names and repeat --file if needed
  --lang <locale>   Check only specific locales; provide space-separated locales and repeat --lang if needed
  --auto-remove     Remove extra keys automatically
  -h, --help        Show help

Examples:
  pnpm run i18n:check --file app billing --lang zh-Hans ja-JP
  pnpm run i18n:check --auto-remove
`)
}

async function getKeysFromLanguage(language) {
  const allKeys = []
  for (const localesDir of allLocalesDirs) {
    const folderPath = path.join(localesDir, language)
    if (!fs.existsSync(folderPath)) continue
    const files = fs.readdirSync(folderPath)
    const translationFiles = files.filter((file) => file.endsWith('.json'))

    for (const file of translationFiles) {
      const filePath = path.join(folderPath, file)
      const fileName = file.replace(/\.json$/, '') // Remove file extension
      const camelCaseFileName = fileName.replace(/[-_](.)/g, (_, c) => c.toUpperCase()) // Convert to camel case

      try {
        const content = fs.readFileSync(filePath, 'utf8')
        const translationObj = JSON.parse(content)

        if (!translationObj || typeof translationObj !== 'object') {
          console.error(`Error parsing file: ${filePath}`)
          throw new Error(`Error parsing file: ${filePath}`)
        }

        // Flat structure: just get all keys directly
        const fileKeys = Object.keys(translationObj).map((key) => `${camelCaseFileName}.${key}`)
        allKeys.push(...fileKeys)
      } catch (error) {
        console.error(`Error processing file ${filePath}:`, error.message)
        throw error
      }
    }
  }
  return allKeys
}

async function removeExtraKeysFromFile(language, fileName, extraKeys) {
  const filePath = resolveLocaleFilePath(language, fileName)

  if (!fs.existsSync(filePath)) {
    console.log(`⚠️  File not found: ${filePath}`)
    return false
  }

  try {
    // Filter keys that belong to this file
    const camelCaseFileName = fileName.replace(/[-_](.)/g, (_, c) => c.toUpperCase())
    const fileSpecificKeys = extraKeys
      .filter((key) => key.startsWith(`${camelCaseFileName}.`))
      .map((key) => key.substring(camelCaseFileName.length + 1)) // Remove file prefix

    if (fileSpecificKeys.length === 0) return false

    console.log(`🔄 Processing file: ${filePath}`)

    // Read and parse JSON
    const content = fs.readFileSync(filePath, 'utf8')
    const translationObj = JSON.parse(content)

    let modified = false

    // Remove each extra key (flat structure - direct property deletion)
    for (const keyToRemove of fileSpecificKeys) {
      if (keyToRemove in translationObj) {
        delete translationObj[keyToRemove]
        console.log(`🗑️  Removed key: ${keyToRemove}`)
        modified = true
      } else {
        console.log(`⚠️  Could not find key: ${keyToRemove}`)
      }
    }

    if (modified) {
      // Write back to file
      const newContent = `${JSON.stringify(translationObj, null, 2)}\n`
      fs.writeFileSync(filePath, newContent)
      console.log(`💾 Updated file: ${filePath}`)
      return true
    }

    return false
  } catch (error) {
    console.error(`Error processing file ${filePath}:`, error.message)
    return false
  }
}

function readLocaleFile(language, fileName) {
  const filePath = resolveLocaleFilePath(language, fileName)

  if (!fs.existsSync(filePath)) return null

  try {
    const parsed = JSON.parse(fs.readFileSync(filePath, 'utf8'))
    return parsed && typeof parsed === 'object' ? parsed : null
  } catch (error) {
    console.error(`Error processing file ${filePath}:`, error.message)
    return null
  }
}

function listLanguageFileNames(language) {
  const names = new Set()
  for (const localesDir of allLocalesDirs) {
    const folderPath = path.join(localesDir, language)
    if (!fs.existsSync(folderPath)) continue
    for (const file of fs.readdirSync(folderPath)) {
      if (file.endsWith('.json')) names.add(file.replace(/\.json$/, ''))
    }
  }
  return Array.from(names)
}

function listSourceFileNames() {
  return listLanguageFileNames(targetLanguage)
}

// Add command line argument support
const args = parseArgs(process.argv)
const targetFiles = Array.from(new Set(args.files))
const targetLangs = Array.from(new Set(args.languages))
const autoRemove = args.autoRemove

async function main() {
  const compareKeysCount = async () => {
    let hasDiff = false
    const allTargetKeys = await getKeysFromLanguage(targetLanguage)

    // Filter target keys by file if specified
    const camelTargetFiles = targetFiles.map((file) =>
      file.replace(/[-_](.)/g, (_, c) => c.toUpperCase()),
    )
    const targetKeys = targetFiles.length
      ? allTargetKeys.filter((key) => camelTargetFiles.some((file) => key.startsWith(`${file}.`)))
      : allTargetKeys

    // Filter languages by target language if specified
    const languagesToProcess = targetLangs.length ? targetLangs : languages

    const allLanguagesKeys = await Promise.all(
      languagesToProcess.map((language) => getKeysFromLanguage(language)),
    )

    // Filter language keys by file if specified
    const languagesKeys = targetFiles.length
      ? allLanguagesKeys.map((keys) =>
          keys.filter((key) => camelTargetFiles.some((file) => key.startsWith(`${file}.`))),
        )
      : allLanguagesKeys

    const sourceKeys = new Set(targetKeys)
    const comparison = languagesToProcess.reduce((result, language, index) => {
      const keys = languagesKeys[index]
      const missing = findMissingKeys(targetKeys, new Set(keys), language)
      const extra = keys.filter((key) => !getTranslationSourceKey(sourceKeys, key, language))
      result[language] = missing.length - extra.length
      return result
    }, {})

    console.log(comparison)

    // Print missing keys and extra keys
    for (let index = 0; index < languagesToProcess.length; index++) {
      const language = languagesToProcess[index]
      const languageKeys = languagesKeys[index]
      const missingKeys = findMissingKeys(targetKeys, new Set(languageKeys), language)
      const extraKeys = languageKeys.filter(
        (key) => !getTranslationSourceKey(sourceKeys, key, language),
      )

      console.log(`Missing keys in ${language}:`, missingKeys)
      if (missingKeys.length > 0) hasDiff = true

      // Show extra keys only when there are extra keys (negative difference)
      if (extraKeys.length > 0) {
        console.log(`Extra keys in ${language} (not in ${targetLanguage}):`, extraKeys)

        // Auto-remove extra keys if flag is set
        if (autoRemove) {
          console.log(`\n🤖 Auto-removing extra keys from ${language}...`)

          // Get all translation files across core and enabled extension locale directories
          const files = listLanguageFileNames(language).filter(
            (f) => targetFiles.length === 0 || targetFiles.includes(f),
          )

          let totalRemoved = 0
          for (const fileName of files) {
            const removed = await removeExtraKeysFromFile(language, fileName, extraKeys)
            if (removed) totalRemoved++
          }

          const updatedKeys = await getKeysFromLanguage(language)
          const scopedUpdatedKeys = targetFiles.length
            ? updatedKeys.filter((key) =>
                camelTargetFiles.some((file) => key.startsWith(`${file}.`)),
              )
            : updatedKeys
          const remainingExtraKeys = scopedUpdatedKeys.filter(
            (key) => !getTranslationSourceKey(sourceKeys, key, language),
          )
          if (remainingExtraKeys.length > 0) {
            console.error(
              `Remaining extra keys in ${language} after auto-removal:`,
              remainingExtraKeys,
            )
            hasDiff = true
          }

          console.log(`✅ Auto-removal completed for ${language}. Modified ${totalRemoved} files.`)
        } else {
          hasDiff = true
        }
      }
    }

    return hasDiff
  }

  const compareValues = () => {
    let hasDiff = false
    const fileNames = targetFiles.length ? targetFiles : listSourceFileNames()
    const languagesToProcess = (targetLangs.length ? targetLangs : languages).filter(
      (language) => language !== targetLanguage,
    )

    for (const language of languagesToProcess) {
      const issueLines = []

      for (const fileName of fileNames) {
        const source = readLocaleFile(targetLanguage, fileName)
        const translation = readLocaleFile(language, fileName)
        if (!source || !translation) continue

        for (const issue of findValueIssues(source, translation, language))
          issueLines.push(formatValueIssue(fileName, issue))
      }

      if (issueLines.length) {
        hasDiff = true
        console.log(`Placeholder and tag mismatches in ${language}:`)
        issueLines.forEach((line) => console.log(`  ${line}`))
      }
    }

    return hasDiff
  }

  console.log('🚀 Starting i18n:check script...')
  if (targetFiles.length) console.log(`📁 Checking files: ${targetFiles.join(', ')}`)

  if (targetLangs.length) console.log(`🌍 Checking languages: ${targetLangs.join(', ')}`)

  if (autoRemove) console.log('🤖 Auto-remove mode: ENABLED')

  const hasKeyDiff = await compareKeysCount()
  const hasValueDiff = compareValues()
  if (hasKeyDiff || hasValueDiff) {
    console.error('\n❌ i18n files are not aligned. Fix issues above.')
    process.exitCode = 1
  } else {
    console.log('\n✅ All i18n files are in sync')
  }
}

async function bootstrap() {
  if (args.help) {
    printHelp()
    return
  }

  if (args.errors.length) {
    args.errors.forEach((message) => console.error(`❌ ${message}`))
    printHelp()
    process.exit(1)
    return
  }

  const unknownLangs = targetLangs.filter((lang) => !languages.includes(lang))
  if (unknownLangs.length) {
    console.error(`❌ Unsupported languages: ${unknownLangs.join(', ')}`)
    process.exit(1)
    return
  }

  await main()
}

bootstrap().catch((error) => {
  console.error('❌ Unexpected error:', error.message)
  process.exit(1)
})
