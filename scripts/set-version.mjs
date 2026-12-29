// Synchronises the release version across root tooling, backend and CMS.
// Called by @semantic-release/exec in the prepare step:
//   node scripts/set-version.mjs <version>
import { readFileSync, writeFileSync } from 'node:fs'

const version = process.argv[2]
if (!version || !/^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/.test(version)) {
  console.error(`Invalid or missing version: ${version ?? ''}`)
  process.exit(1)
}

function updateJson(path, update) {
  const pkg = JSON.parse(readFileSync(path, 'utf8'))
  update(pkg)
  writeFileSync(path, `${JSON.stringify(pkg, null, 2)}\n`)
}

function updateText(path, pattern, replacement, expected) {
  const content = readFileSync(path, 'utf8')
  const updated = content.replace(pattern, replacement)
  if (updated === content && !content.includes(expected)) {
    console.error(`Could not find expected version line in ${path}`)
    process.exit(1)
  }
  writeFileSync(path, updated)
}

// Root release tooling
updateJson('package.json', (pkg) => {
  pkg.version = version
})
updateJson('package-lock.json', (pkg) => {
  pkg.version = version
  if (pkg.packages?.['']) {
    pkg.packages[''].version = version
  }
})

// backend/pyproject.toml
updateText(
  'backend/pyproject.toml',
  /^version = ".*"$/m,
  `version = "${version}"`,
  `version = "${version}"`,
)

// backend/app/__init__.py (served by GET / and OpenAPI info)
updateText(
  'backend/app/__init__.py',
  /^__version__ = ".*"$/m,
  `__version__ = "${version}"`,
  `__version__ = "${version}"`,
)

// cms/package.json
updateJson('cms/package.json', (pkg) => {
  pkg.version = version
})

// cms/package-lock.json (root version and packages[""].version only)
updateJson('cms/package-lock.json', (pkg) => {
  pkg.version = version
  if (pkg.packages?.['']) {
    pkg.packages[''].version = version
  }
})

console.log(`Updated root, backend and CMS versions to ${version}`)
