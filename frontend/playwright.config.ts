import { defineConfig, devices } from '@playwright/test'
import os from 'node:os'
import path from 'node:path'

const root = process.env.MANXIANG_REPO_ROOT || path.resolve('..')
const python = process.env.MANXIANG_PYTHON || path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
const dataDir = process.env.MANXIANG_E2E_DATA_DIR || path.join(os.tmpdir(), 'manxiang-e2e-runtime')
const port = process.env.MANXIANG_E2E_PORT || '8000'
export default defineConfig({
  testDir: './tests', timeout: 40_000, workers: 1,
  outputDir: process.env.MANXIANG_TEST_OUTPUT || path.join(os.tmpdir(), 'manxiang-e2e-results'),
  reporter: 'list',
  use: {baseURL: `http://127.0.0.1:${port}`, trace: 'off', screenshot: 'only-on-failure',
    channel: process.env.MANXIANG_BROWSER_CHANNEL || undefined},
  projects: [
    {name: 'desktop', use: {...devices['Desktop Chrome'], viewport: {width: 1366, height: 900}}},
    {name: 'mobile', use: {...devices['Desktop Chrome'], viewport: {width: 360, height: 800}}},
  ],
  webServer: {
    command: `"${python}" -m app.cli --port ${port} --data-dir "${dataDir}"`,
    cwd: path.join(root, 'backend'), url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: !!process.env.MANXIANG_REUSE_SERVER,
    env: {PYTHONDONTWRITEBYTECODE: '1', PYTHONUTF8: '1'},
  },
})
