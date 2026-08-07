/**
 * Centralized, typed access to environment variables.
 *
 * Only `NEXT_PUBLIC_*` variables are readable in the browser; anything else
 * added here is server-only. Nothing outside this module should read
 * `process.env` directly.
 */

function requireEnv(name: string, value: string | undefined, fallback?: string): string {
  if (value !== undefined && value !== '') {
    return value;
  }
  if (fallback !== undefined) {
    return fallback;
  }
  throw new Error(`Missing required environment variable: ${name}`);
}

export const env = {
  appEnv: requireEnv('NEXT_PUBLIC_APP_ENV', process.env.NEXT_PUBLIC_APP_ENV, 'development'),
  apiBaseUrl: requireEnv(
    'NEXT_PUBLIC_API_BASE_URL',
    process.env.NEXT_PUBLIC_API_BASE_URL,
    'http://localhost:8000/api/v1',
  ),
} as const;
