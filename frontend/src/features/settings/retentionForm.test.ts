import { describe, expect, it } from 'vitest';

import { ApiError } from '../../api/client';
import { strings } from '../../strings';
import { makeDigestSettings } from '../../test/fixtures';
import { initialRetentionState, retentionServerErrors, toRetentionPatch, validateRetention } from './retentionForm';

const STATE = initialRetentionState(makeDigestSettings());

describe('retentionForm', () => {
  it('takes results of 0 or 23 to 3650 days, as the API does', () => {
    for (const ok of ['0', '23', '90', '3650']) {
      expect(validateRetention({ ...STATE, results: ok })).toEqual({});
    }
    for (const refused of ['1', '22', '3651']) {
      expect(validateRetention({ ...STATE, results: refused }).results).toBe(strings.settings.retentionResultsRange);
    }
  });

  it('takes raw messages and the audit log from 0 to 3650 days', () => {
    for (const field of ['raw', 'audit'] as const) {
      for (const ok of ['0', '1', '22', '3650']) {
        expect(validateRetention({ ...STATE, [field]: ok })).toEqual({});
      }
      expect(validateRetention({ ...STATE, [field]: '3651' })[field]).toBe(strings.settings.retentionRange);
    }
  });

  it('refuses anything but a whole number of days', () => {
    for (const field of ['raw', 'results', 'audit'] as const) {
      for (const refused of ['30.5', '-1', '1e2', '+30', '30 days', 'abc', '0x1F']) {
        expect(validateRetention({ ...STATE, [field]: refused })[field]).toBe(strings.settings.retentionWhole);
      }
      expect(validateRetention({ ...STATE, [field]: '  ' })[field]).toBe(strings.settings.retentionRequired);
    }
  });

  it('sends only what changed, as integers; an empty patch means nothing to send', () => {
    const settings = makeDigestSettings();
    expect(toRetentionPatch(STATE, settings)).toEqual({});
    expect(toRetentionPatch({ ...STATE, raw: '0', results: ' 23 ' }, settings)).toEqual({ retention_raw_days: 0, retention_results_days: 23 });
    expect(toRetentionPatch({ ...STATE, audit: '3650' }, settings)).toEqual({ retention_audit_days: 3650 });
  });

  it('maps the API field errors under the form keys, in plain words', () => {
    const error = new ApiError({
      title: 'Invalid request',
      status: 422,
      errors: [
        { field: 'body.retention_results_days', message: 'Value error, must be 0 (keep everything) or at least 23 days: the evaluator reads up to 22 days of results for a job' },
        { field: 'body.retention_audit_days', message: 'Input should be less than or equal to 3650' },
        { field: 'body.digest_timezone', message: 'Not a retention field' },
      ],
    });
    expect(retentionServerErrors(error)).toEqual({
      results: 'Must be 0 (keep everything) or at least 23 days: the evaluator reads up to 22 days of results for a job',
      audit: 'Input should be less than or equal to 3650',
    });
  });
});
