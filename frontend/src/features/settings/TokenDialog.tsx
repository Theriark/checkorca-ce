/**
 * New API token: label and scope, then the one-time reveal panel with the
 * value in JetBrains Mono, a Copy button and the warning that this is the
 * only time it is shown.
 *
 * The value lives only in this component's state: it is never written to the
 * TanStack Query cache (creation is a plain call, see accessQueries), the
 * address, browser storage or the console. Closing the panel clears it and
 * unmounting drops it, so a reload shows only the list.
 */
import { KeyRound, Plus } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';

import { TOKEN_SCOPES, type TokenScope } from '../../api/users';
import { Alert } from '../../components/ui/Alert';
import { Button } from '../../components/ui/Button';
import { CopyField } from '../../components/ui/CopyField';
import { Dialog } from '../../components/ui/Dialog';
import { Input } from '../../components/ui/Input';
import { useToast } from '../../components/ui/useToast';
import { strings } from '../../strings';
import { ScopeBadge } from './AccessBadges';
import { SCOPE_ICONS } from './access';
import { ChoicePicker } from './ChoicePicker';
import { MAX_LABEL, labelProblem, serverRefusal } from './accessForm';
import { useCreateToken } from './accessQueries';
import '../features.css';

const SCOPE_CHOICES = TOKEN_SCOPES.map((scope) => ({ value: scope, label: strings.tokens.scopes[scope], lead: strings.tokens.scopeLead[scope], icon: SCOPE_ICONS[scope] }));

interface Revealed {
  readonly label: string;
  readonly scope: TokenScope;
  readonly value: string;
}

function TokenForm({ labelRef, onCreated, onCancel }: { readonly labelRef: React.RefObject<HTMLInputElement | null>; readonly onCreated: (revealed: Revealed) => void; readonly onCancel: () => void }) {
  const { toast } = useToast();
  const createToken = useCreateToken();
  const [label, setLabel] = useState('');
  const [scope, setScope] = useState<TokenScope>('ingest');
  const [error, setError] = useState<string | undefined>();
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const problem = labelProblem(label);
    setError(problem);
    setFormError(null);
    if (problem) {
      return;
    }
    setBusy(true);
    try {
      const { row, value } = await createToken({ label: label.trim(), scope });
      toast({ tone: 'success', title: strings.tokens.created, description: row.label });
      onCreated({ label: row.label, scope: row.scope, value });
    } catch (caught) {
      const refusal = serverRefusal<'label'>(caught, ['label']);
      setError(refusal.fields.label);
      setFormError(refusal.form);
      setBusy(false);
    }
  };

  return (
    <form className="co-form" onSubmit={(event) => void onSubmit(event)} noValidate>
      {formError && <Alert tone="danger">{formError}</Alert>}
      <Input
        ref={labelRef}
        label={strings.tokens.label}
        value={label}
        required
        disabled={busy}
        maxLength={MAX_LABEL}
        hint={strings.tokens.labelHint}
        error={error}
        onChange={(event) => setLabel(event.target.value)}
      />
      <ChoicePicker label={strings.tokens.scope} choices={SCOPE_CHOICES} value={scope} onChange={setScope} disabled={busy} />
      <div className="co-dialog__actions">
        <Button variant="ghost" onClick={onCancel} disabled={busy}>
          {strings.common.cancel}
        </Button>
        <Button type="submit" variant="primary" iconStart={<Plus size={16} />} loading={busy} loadingLabel={strings.tokens.creating}>
          {strings.tokens.create}
        </Button>
      </div>
    </form>
  );
}

function RevealPanel({ revealed, onClose }: { readonly revealed: Revealed; readonly onClose: () => void }) {
  const panelRef = useRef<HTMLDivElement>(null);
  // The form that had focus is gone: focus moves to the Copy button.
  useEffect(() => {
    panelRef.current?.querySelector<HTMLButtonElement>('.co-copyfield button')?.focus();
  }, []);
  return (
    <div ref={panelRef} className="co-reveal co-token-reveal" data-testid="token-reveal">
      <div className="co-reveal__head">
        <ScopeBadge scope={revealed.scope} />
        <span className="co-reveal__label">{revealed.label}</span>
      </div>
      <Alert tone="warning" title={strings.tokens.shownOnce}>
        {strings.tokens.shownOnceLead}
      </Alert>
      <CopyField className="co-token-reveal__value" label={strings.tokens.value} value={revealed.value} unavailable={strings.common.none} />
      <div className="co-dialog__actions">
        <Button variant="primary" iconStart={<KeyRound size={16} />} onClick={onClose}>
          {strings.tokens.done}
        </Button>
      </div>
    </div>
  );
}

export function TokenDialog({ open, onOpenChange }: { readonly open: boolean; readonly onOpenChange: (open: boolean) => void }) {
  const labelRef = useRef<HTMLInputElement>(null);
  const [revealed, setRevealed] = useState<Revealed | null>(null);
  const close = () => {
    setRevealed(null);
    onOpenChange(false);
  };
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          close();
        }
      }}
      title={revealed ? strings.tokens.revealTitle : strings.tokens.newTitle}
      description={revealed ? strings.tokens.revealLead : strings.tokens.newLead}
      initialFocusRef={revealed ? undefined : labelRef}
    >
      {open && (revealed ? <RevealPanel revealed={revealed} onClose={close} /> : <TokenForm labelRef={labelRef} onCreated={setRevealed} onCancel={close} />)}
    </Dialog>
  );
}
