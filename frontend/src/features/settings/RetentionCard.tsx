/**
 * The Retention card of /settings: how many days the daily purge keeps raw
 * messages, results (with their occurrences, flips and notifications) and
 * audit events (retention_raw_days, retention_results_days,
 * retention_audit_days). Save sends only what changed; a wrong value is
 * refused before sending, and the server's field message lands under its
 * field. Focus goes to the first field in error.
 */
import { Save } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';

import { toApiError } from '../../api/client';
import type { DigestSettingsOut } from '../../api/notifications';
import { Alert } from '../../components/ui/Alert';
import { Button } from '../../components/ui/Button';
import { Input } from '../../components/ui/Input';
import { useToast } from '../../components/ui/useToast';
import { strings } from '../../strings';
import { errorSentence } from '../shared/errors';
import { useUpdateDigestSettings } from '../notifications/queries';
import {
  initialRetentionState,
  RETENTION_FIELDS,
  retentionServerErrors,
  toRetentionPatch,
  validateRetention,
  type RetentionField,
  type RetentionFormErrors,
  type RetentionFormState,
} from './retentionForm';

const COPY: Record<RetentionField, { readonly label: 'retentionRaw' | 'retentionResults' | 'retentionAudit'; readonly hint: 'retentionRawHint' | 'retentionResultsHint' | 'retentionAuditHint' }> = {
  raw: { label: 'retentionRaw', hint: 'retentionRawHint' },
  results: { label: 'retentionResults', hint: 'retentionResultsHint' },
  audit: { label: 'retentionAudit', hint: 'retentionAuditHint' },
};

export function RetentionCard({ settings }: { readonly settings: DigestSettingsOut }) {
  const copy = strings.settings;
  const { toast } = useToast();
  const update = useUpdateDigestSettings();
  const [state, setState] = useState<RetentionFormState>(() => initialRetentionState(settings));
  const [errors, setErrors] = useState<RetentionFormErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const refs = useRef(new Map<RetentionField, HTMLInputElement>());
  const busy = update.isPending;

  // The first field in error takes the focus once the fields are enabled
  // again (they are disabled while a save is in flight).
  const pendingFocus = useRef<RetentionField | null>(null);
  useEffect(() => {
    if (pendingFocus.current && !busy) {
      refs.current.get(pendingFocus.current)?.focus();
      pendingFocus.current = null;
    }
  }, [errors, busy]);

  const focusFirst = (found: RetentionFormErrors) => {
    pendingFocus.current = RETENTION_FIELDS.find((field) => found[field]) ?? null;
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found = validateRetention(state);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length > 0) {
      focusFirst(found);
      return;
    }
    const patch = toRetentionPatch(state, settings);
    if (Object.keys(patch).length === 0) {
      toast({ tone: 'info', title: copy.unchanged });
      return;
    }
    try {
      const saved = await update.mutateAsync(patch);
      setState(initialRetentionState(saved));
      toast({ tone: 'success', title: copy.retentionSaved });
    } catch (caught) {
      const error = toApiError(caught);
      const fieldErrors = retentionServerErrors(error);
      setErrors(fieldErrors);
      if (Object.keys(fieldErrors).length === 0) {
        setFormError(errorSentence(error));
      } else {
        focusFirst(fieldErrors);
      }
    }
  };

  return (
    <section className="co-card" aria-labelledby="settings-retention-title" data-testid="retention-card">
      <div className="co-card__head">
        <h2 id="settings-retention-title" className="co-card__title">
          {copy.retentionTitle}
        </h2>
        <p className="co-card__lead">{copy.retentionLead}</p>
      </div>
      <form className="co-form" onSubmit={(event) => void onSubmit(event)} noValidate>
        {formError && <Alert tone="danger">{formError}</Alert>}
        <div className="co-form__row co-form__row--retention">
          {RETENTION_FIELDS.map((field) => (
            <Input
              key={field}
              ref={(element) => {
                if (element) {
                  refs.current.set(field, element);
                } else {
                  refs.current.delete(field);
                }
              }}
              label={
                <>
                  {copy[COPY[field].label]}
                  {/* The visible unit sits inside the field; the screen reader hears it in the name. */}
                  {' '}
                  <span className="sr-only">({copy.retentionUnit})</span>
                </>
              }
              type="text"
              inputMode="numeric"
              autoComplete="off"
              mono
              value={state[field]}
              required
              disabled={busy}
              hint={copy[COPY[field].hint]}
              error={errors[field]}
              trailing={
                <span className="co-retention__unit" aria-hidden="true">
                  {copy.retentionUnit}
                </span>
              }
              onChange={(event) => {
                const value = event.target.value;
                setState((current) => ({ ...current, [field]: value }));
              }}
            />
          ))}
        </div>
        <Button type="submit" variant="primary" iconStart={<Save size={16} />} loading={busy} loadingLabel={strings.common.saving}>
          {copy.retentionSave}
        </Button>
      </form>
    </section>
  );
}
