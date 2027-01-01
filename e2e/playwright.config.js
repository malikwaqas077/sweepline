import {defineConfig} from '@playwright/test';
const base = process.env.BASE_URL;
export default defineConfig({
  testDir: '.', timeout: 90000, workers: 2, expect: {timeout: 20000},
  use: {baseURL: base ?? 'http://127.0.0.1:8598/', launchOptions: {executablePath: process.env.PW_CHROME || undefined}},
  webServer: base ? undefined : {command: 'cd .. && .venv/bin/uvicorn sweepline.api:app --port 8598', url: 'http://127.0.0.1:8598/api/health', timeout: 90000},
});
