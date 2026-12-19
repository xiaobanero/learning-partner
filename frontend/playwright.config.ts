import { defineConfig } from '@playwright/test'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const baseURL = 'http://127.0.0.1:18731'
const data = mkdtempSync(join(tmpdir(), 'study-buddy-e2e-'))
const releaseData = join(tmpdir(), 'study-buddy-release-e2e')
// Only the runner clears the shared release data directory; worker processes
// reuse the directory while the test server is running.
if (!process.env.TEST_WORKER_INDEX) rmSync(releaseData, { recursive: true, force: true })
export default defineConfig({
  testDir: './e2e',
  use: { baseURL, screenshot: 'only-on-failure', channel: process.env.PLAYWRIGHT_CHANNEL },
  webServer: [
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18738 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-qa-')), ACCESS_MODE: 'local', TAVILY_BASE_URL: 'http://127.0.0.1:18732' },
      url: 'http://127.0.0.1:18738/api/v1/health'
    },
    {
      command: 'python -m uvicorn stub_server:app --app-dir ../backend/tests --host 127.0.0.1 --port 18732 --no-access-log',
      url: 'http://127.0.0.1:18732/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18733 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-libraries-')), ACCESS_MODE: 'local' },
      url: 'http://127.0.0.1:18733/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18731 --no-access-log',
      env: { APP_DATA_DIR: data, ACCESS_MODE: 'local', TAVILY_BASE_URL: 'http://127.0.0.1:18732' },
      url: baseURL + '/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18735 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-ingest-')), ACCESS_MODE: 'local' },
      url: 'http://127.0.0.1:18735/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18736 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-notes-')), ACCESS_MODE: 'local' },
      url: 'http://127.0.0.1:18736/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18737 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-search-')), ACCESS_MODE: 'local' },
      url: 'http://127.0.0.1:18737/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18739 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-reader-')), ACCESS_MODE: 'local', TAVILY_BASE_URL: 'http://127.0.0.1:18732' },
      url: 'http://127.0.0.1:18739/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18740 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-onboarding-')), ACCESS_MODE: 'local', TAVILY_BASE_URL: 'http://127.0.0.1:18732' },
      url: 'http://127.0.0.1:18740/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18741 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-palette-')), ACCESS_MODE: 'local', TAVILY_BASE_URL: 'http://127.0.0.1:18732' },
      url: 'http://127.0.0.1:18741/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18742 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-organization-')), ACCESS_MODE: 'local', TAVILY_BASE_URL: 'http://127.0.0.1:18732' },
      url: 'http://127.0.0.1:18742/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18743 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-lifecycle-')), ACCESS_MODE: 'local', TAVILY_BASE_URL: 'http://127.0.0.1:18732' },
      url: 'http://127.0.0.1:18743/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18744 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-skills-')), ACCESS_MODE: 'local' },
      url: 'http://127.0.0.1:18744/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18745 --no-access-log',
      env: { APP_DATA_DIR: mkdtempSync(join(tmpdir(), 'study-buddy-explain-')), ACCESS_MODE: 'local', TAVILY_BASE_URL: 'http://127.0.0.1:18732' },
      url: 'http://127.0.0.1:18745/api/v1/health'
    },
    {
      command: 'python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18746 --no-access-log',
      env: { APP_DATA_DIR: releaseData, ACCESS_MODE: 'local', TAVILY_BASE_URL: 'http://127.0.0.1:18732' },
      url: 'http://127.0.0.1:18746/api/v1/health'
    },
    {
      command: 'python -m tests.serve_public',
      cwd: join(fileURLToPath(new URL('.', import.meta.url)), '../backend'),
      url: 'https://127.0.0.1:18734/api/v1/health',
      ignoreHTTPSErrors: true
    }
  ]
})
