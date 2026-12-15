/** Local checks of the add-user, new-password and new-token forms, the same
 *  limits the API applies (12 to 128 characters for a password, a label of 1
 *  to 100), and the mapping of the API's refusals to the field they name. */
import { toApiError } from '../../api/client';
import { strings } from '../../strings';
import { errorSentence } from '../shared/errors';

export const MIN_PASSWORD = 12;
export const MAX_PASSWORD = 128;
export const MAX_LABEL = 100;

export function passwordProblem(password: string): string | undefined {
  if (password.length < MIN_PASSWORD) {
    return strings.users.passwordShort;
  }
  if (password.length > MAX_PASSWORD) {
    return strings.users.passwordLong;
  }
  return undefined;
}

export function emailProblem(email: string): string | undefined {
  const value = email.trim();
  if (!value) {
    return strings.users.emailRequired;
  }
  if (!/^[^\s@]+@[^\s@]+$/.test(value)) {
    return strings.users.emailInvalid;
  }
  return undefined;
}

export function labelProblem(label: string): string | undefined {
  const value = label.trim();
  if (!value) {
    return strings.tokens.labelRequired;
  }
  if (value.length > MAX_LABEL) {
    return strings.tokens.labelLong;
  }
  return undefined;
}

export interface ServerRefusal<F extends string> {
  readonly fields: Partial<Record<F, string>>;
  /** The sentence above the form when no field carries the refusal. */
  readonly form: string | null;
}

/** The API's answer as readable text: a taken address (409) under the e-mail
 *  field, a 422 under the field it names, anything else above the form. */
export function serverRefusal<F extends string>(caught: unknown, fields: readonly F[]): ServerRefusal<F> {
  const error = toApiError(caught);
  if (error.status === 409 && fields.includes('email' as F) && /e-?mail|address/i.test(`${error.title} ${error.detail ?? ''}`)) {
    return { fields: { email: strings.users.emailTaken } as Partial<Record<F, string>>, form: null };
  }
  const found: Partial<Record<F, string>> = {};
  if (error.status === 422) {
    for (const field of fields) {
      const message = error.fieldMessage(field);
      if (message) {
        found[field] = message;
      }
    }
  }
  return { fields: found, form: Object.keys(found).length > 0 ? null : errorSentence(error) };
}
