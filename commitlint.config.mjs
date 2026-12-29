/** @type {import('@commitlint/types').UserConfig} */
export default {
  extends: ['@commitlint/config-conventional'],
  rules: {
    // Keep the scope vocabulary aligned with the repository layout.
    'scope-enum': [
      2,
      'always',
      ['backend', 'cms', 'deps', 'release', 'ci', 'docs', 'repo'],
    ],
  },
}
