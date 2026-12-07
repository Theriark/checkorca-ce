/** The retention form: validation and the PATCH body (DigestSettingsPatch in
 *  docs/openapi.json). Each field is a whole number of days, 0 to 3650, where
 *  0 keeps everything. Results take 0 or at least 23 days: the evaluator reads
 *  up to 22 days of results for a job (MAX_WINDOW in app/evaluator/machine.py),
 *  so a shorter retention would purge runs it still reads and turn them into
 *  false missed alerts. The server checks all of it again. */
import type { ApiError } from '../../api/client';
import type { DigestSettingsOut, DigestSettingsPatch } from '../../api/notifications';
import { strings } from '../../strings';

export const RETENTION_FIELDS = ['raw', 'results', 'audit'] as const;
export type RetentionField = (typeof RETENTION_FIELDS)[number];

export type RetentionFormState = Readonly<Record<RetentionField, string>>;
export type RetentionFormErrors = Partial<Record<RetentionField, string>>;

export const MAX_RETENTION_DAYS = 3650;
export const MIN_RESULTS_RETENTION_DAYS = 23;

const API_FIELD: Record<RetentionField, 'retention_raw_days' | 'retention_results_days' | 'retention_audit_days'> = {
  raw: 'retention_raw_days',
  results: 'retention_results_days',
  audit: 'retention_audit_days',
};

export function initialRetentionState(settings: DigestSettingsOut): RetentionFormState {
  return {
    raw: String(settings.retention_raw_days),
    results: String(settings.retention_results_days),
    audit: String(settings.retention_audit_days),
  };
}

// Digits only: no sign, decimal point or exponent, as the API takes strict
// integers.
const WHOLE = /^\d+$/;

function fieldError(field: RetentionField, raw: string): string | undefined {
  const copy = strings.settings;
  const value = raw.trim();
  if (!value) {
    return copy.retentionRequired;
  }
  if (!WHOLE.test(value)) {
    return copy.retentionWhole;
  }
  const days = Number(value);
  if (field === 'results') {
    return days === 0 || (days >= MIN_RESULTS_RETENTION_DAYS && days <= MAX_RETENTION_DAYS) ? undefined : copy.retentionResultsRange;
  }
  return days <= MAX_RETENTION_DAYS ? undefined : copy.retentionRange;
}

export function validateRetention(state: RetentionFormState): RetentionFormErrors {
  const errors: RetentionFormErrors = {};
  for (const field of RETENTION_FIELDS) {
    const message = fieldError(field, state[field]);
    if (message) {
      errors[field] = message;
    }
  }
  return errors;
}

/** Only what changed, as integers; call after validateRetention passed. */
export function toRetentionPatch(state: RetentionFormState, settings: DigestSettingsOut): DigestSettingsPatch {
  const patch: DigestSettingsPatch = {};
  for (const field of RETENTION_FIELDS) {
    const days = Number(state[field].trim());
    if (days !== settings[API_FIELD[field]]) {
      patch[API_FIELD[field]] = days;
    }
  }
  return patch;
}

/** The server's field errors under the form's keys, in plain words: the
 *  "Value error, " prefix of a validator message is dropped. */
export function retentionServerErrors(error: ApiError): RetentionFormErrors {
  const errors: RetentionFormErrors = {};
  for (const item of error.errors) {
    const name = item.field.split('.').pop() ?? '';
    const field = RETENTION_FIELDS.find((key) => API_FIELD[key] === name);
    if (field && !errors[field]) {
      const message = item.message.replace(/^Value error, /, '');
      errors[field] = message.charAt(0).toUpperCase() + message.slice(1);
    }
  }
  return errors;
}
