/** The dialogs of the Users page that take input: Add user (e-mail, role,
 *  initial password) and Set a new password. The form is mounted only while
 *  the dialog is open, so a closed dialog keeps no password in memory; the
 *  request is a plain call (no mutation cache), and the dialog cannot be
 *  closed while it is in flight. The API's refusals land under the field
 *  they name, or above the form. */
import { KeyRound, UserPlus } from 'lucide-react';
import { useRef, useState, type FormEvent } from 'react';

import { USER_ROLES, type UserOut, type UserRole } from '../../api/users';
import { Alert } from '../../components/ui/Alert';
import { Button } from '../../components/ui/Button';
import { Dialog } from '../../components/ui/Dialog';
import { Input } from '../../components/ui/Input';
import { useToast } from '../../components/ui/useToast';
import { fill } from '../../lib/format';
import { strings } from '../../strings';
import { ROLE_ICONS } from './access';
import { ChoicePicker } from './ChoicePicker';
import { PasswordInput } from './PasswordInput';
import { emailProblem, passwordProblem, serverRefusal } from './accessForm';
import { useCreateUser, useSetPassword } from './accessQueries';
import { useInFlight } from './useInFlight';

const ROLE_CHOICES = USER_ROLES.map((role) => ({ value: role, label: strings.users.roles[role], lead: strings.users.roleLead[role], icon: ROLE_ICONS[role] }));

type AddField = 'email' | 'password';

function AddUserForm({ onDone, emailRef, onBusyChange }: { readonly onDone: () => void; readonly emailRef: React.RefObject<HTMLInputElement | null>; readonly onBusyChange: (busy: boolean) => void }) {
  const { toast } = useToast();
  const createUser = useCreateUser();
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<UserRole>('technician');
  const [password, setPassword] = useState('');
  const [errors, setErrors] = useState<Partial<Record<AddField, string>>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const { busy, setBusy, alive } = useInFlight(onBusyChange);

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found: Partial<Record<AddField, string>> = {};
    const emailError = emailProblem(email);
    const passwordError = passwordProblem(password);
    if (emailError) {
      found.email = emailError;
    }
    if (passwordError) {
      found.password = passwordError;
    }
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length > 0) {
      return;
    }
    setBusy(true);
    try {
      const created = await createUser({ email: email.trim(), role, password });
      if (!alive()) {
        return;
      }
      setBusy(false);
      toast({ tone: 'success', title: strings.users.created, description: created.email });
      onDone();
    } catch (caught) {
      if (!alive()) {
        return;
      }
      setBusy(false);
      const refusal = serverRefusal<AddField>(caught, ['email', 'password']);
      setErrors(refusal.fields);
      setFormError(refusal.form);
    }
  };

  return (
    <form className="co-form" onSubmit={(event) => void onSubmit(event)} noValidate>
      {formError && <Alert tone="danger">{formError}</Alert>}
      <Input
        ref={emailRef}
        label={strings.users.email}
        type="email"
        autoComplete="off"
        spellCheck={false}
        value={email}
        required
        disabled={busy}
        error={errors.email}
        maxLength={320}
        onChange={(event) => setEmail(event.target.value)}
      />
      <ChoicePicker label={strings.users.role} choices={ROLE_CHOICES} value={role} onChange={setRole} disabled={busy} />
      <PasswordInput
        label={strings.users.initialPassword}
        value={password}
        required
        disabled={busy}
        hint={strings.users.passwordHint}
        error={errors.password}
        onChange={(event) => setPassword(event.target.value)}
      />
      <div className="co-dialog__actions">
        <Button variant="ghost" onClick={onDone} disabled={busy}>
          {strings.common.cancel}
        </Button>
        <Button type="submit" variant="primary" iconStart={<UserPlus size={16} />} loading={busy} loadingLabel={strings.common.creating}>
          {strings.users.create}
        </Button>
      </div>
    </form>
  );
}

export function AddUserDialog({ open, onOpenChange }: { readonly open: boolean; readonly onOpenChange: (open: boolean) => void }) {
  const emailRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={strings.users.addTitle} description={strings.users.addLead} initialFocusRef={emailRef} busy={busy}>
      {open && <AddUserForm emailRef={emailRef} onDone={() => onOpenChange(false)} onBusyChange={setBusy} />}
    </Dialog>
  );
}

function PasswordForm({ target, onDone, onBusyChange }: { readonly target: UserOut; readonly onDone: () => void; readonly onBusyChange: (busy: boolean) => void }) {
  const { toast } = useToast();
  const setPasswordOf = useSetPassword();
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | undefined>();
  const [formError, setFormError] = useState<string | null>(null);
  const { busy, setBusy, alive } = useInFlight(onBusyChange);

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const problem = passwordProblem(password);
    setError(problem);
    setFormError(null);
    if (problem) {
      return;
    }
    setBusy(true);
    try {
      await setPasswordOf(target.id, password);
      if (!alive()) {
        return;
      }
      setBusy(false);
      toast({ tone: 'success', title: strings.users.passwordSaved, description: target.email });
      onDone();
    } catch (caught) {
      if (!alive()) {
        return;
      }
      setBusy(false);
      const refusal = serverRefusal<'password'>(caught, ['password']);
      setError(refusal.fields.password);
      setFormError(refusal.form);
    }
  };

  return (
    <form className="co-form" onSubmit={(event) => void onSubmit(event)} noValidate>
      {formError && <Alert tone="danger">{formError}</Alert>}
      <PasswordInput
        label={strings.users.newPassword}
        value={password}
        required
        disabled={busy}
        hint={strings.users.passwordHint}
        error={error}
        onChange={(event) => setPassword(event.target.value)}
      />
      <div className="co-dialog__actions">
        <Button variant="ghost" onClick={onDone} disabled={busy}>
          {strings.common.cancel}
        </Button>
        <Button type="submit" variant="primary" iconStart={<KeyRound size={16} />} loading={busy} loadingLabel={strings.common.saving}>
          {strings.users.passwordSave}
        </Button>
      </div>
    </form>
  );
}

export function PasswordDialog({ target, onClose }: { readonly target: UserOut | null; readonly onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog
      open={target !== null}
      onOpenChange={(next) => {
        if (!next) {
          onClose();
        }
      }}
      title={fill(strings.users.passwordTitle, { name: target?.email ?? '' })}
      description={strings.users.passwordLead}
      size="sm"
      busy={busy}
    >
      {target && <PasswordForm target={target} onDone={onClose} onBusyChange={setBusy} />}
    </Dialog>
  );
}
